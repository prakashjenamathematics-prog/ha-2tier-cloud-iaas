# ==============================================================================
# Private Web Tier: S3 Release Bundle, Ubuntu 24.04 LTS Launch Template & ASG
# ==============================================================================

data "aws_caller_identity" "current" {}

# ------------------------------------------------------------------------------
# Private, Encrypted S3 Bucket & Versioned Application Release Bundle
# ------------------------------------------------------------------------------

resource "aws_s3_bucket" "artifacts" {
  bucket        = "${local.name_prefix}-artifacts-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name = "${local.name_prefix}-artifacts"
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

data "archive_file" "webapp_bundle" {
  type        = "zip"
  source_dir  = "${path.module}/../app"
  output_path = "${path.module}/.build/webapp-release.zip"
  excludes    = ["__pycache__", "*.pyc"]
}

resource "aws_s3_object" "webapp_bundle" {
  bucket = aws_s3_bucket.artifacts.id
  key    = "releases/webapp-${data.archive_file.webapp_bundle.output_sha256}.zip"
  source = data.archive_file.webapp_bundle.output_path
  etag   = data.archive_file.webapp_bundle.output_md5
}

# ------------------------------------------------------------------------------
# Dynamic Canonical Ubuntu 24.04 LTS AMI Lookup
# ------------------------------------------------------------------------------

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "state"
    values = ["available"]
  }
}

# ------------------------------------------------------------------------------
# Launch Template & Auto Scaling Group (Multi-AZ Private App Subnets)
# ------------------------------------------------------------------------------

resource "aws_launch_template" "web" {
  name_prefix            = "${local.name_prefix}-web-"
  image_id               = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  update_default_version = true

  iam_instance_profile {
    arn = aws_iam_instance_profile.ec2_web.arn
  }

  vpc_security_group_ids = [aws_security_group.web.id]

  # Enforce IMDSv2 to mitigate SSRF metadata credential theft
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  block_device_mappings {
    device_name = "/dev/sda1"

    ebs {
      volume_size           = 20
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  user_data = base64encode(templatefile("${path.module}/user_data.sh", {
    aws_region             = var.aws_region
    artifact_bucket        = aws_s3_bucket.artifacts.id
    artifact_key           = aws_s3_object.webapp_bundle.key
    app_env                = var.environment
    app_secret_key         = var.app_secret_key
    db_host                = aws_db_instance.mysql.address
    db_port                = aws_db_instance.mysql.port
    db_name                = var.db_name
    db_user                = var.db_username
    db_password            = var.db_password
    initial_admin_email    = var.initial_admin_email
    initial_admin_password = var.initial_admin_password
    verify_health_b64gz    = base64gzip(file("${path.module}/../scripts/verify_health.sh"))
  }))

  tag_specifications {
    resource_type = "instance"

    tags = {
      Name = "${local.name_prefix}-web"
      Tier = "private-app"
    }
  }

  tag_specifications {
    resource_type = "volume"

    tags = {
      Name = "${local.name_prefix}-web-root"
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_autoscaling_group" "web" {
  name                      = "${local.name_prefix}-asg"
  min_size                  = var.asg_min_size
  desired_capacity          = var.asg_desired_capacity
  max_size                  = var.asg_max_size
  vpc_zone_identifier       = aws_subnet.private_app[*].id
  target_group_arns         = [aws_lb_target_group.web.arn]
  health_check_type         = "ELB"
  health_check_grace_period = 300

  launch_template {
    id      = aws_launch_template.web.id
    version = "$Latest"
  }

  instance_refresh {
    strategy = "Rolling"

    preferences {
      min_healthy_percentage = 50
    }
  }

  tag {
    key                 = "Name"
    value               = "${local.name_prefix}-web"
    propagate_at_launch = true
  }

  depends_on = [
    aws_db_instance.mysql,
    aws_route.private_app_nat,
    aws_s3_object.webapp_bundle,
    aws_iam_role_policy.s3_artifact_read,
  ]
}

resource "aws_autoscaling_policy" "cpu_target" {
  name                   = "${local.name_prefix}-cpu-target-70"
  autoscaling_group_name = aws_autoscaling_group.web.name
  policy_type            = "TargetTrackingScaling"

  target_tracking_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ASGAverageCPUUtilization"
    }
    target_value = 70.0
  }
}
