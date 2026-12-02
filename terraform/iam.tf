# ==============================================================================
# Least-Privilege IAM Role, Instance Profile, Scoped CloudWatch & S3 Artifact Read
# ==============================================================================

resource "aws_cloudwatch_log_group" "webapp" {
  name              = "/aws/ec2/${local.name_prefix}/webapp"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${local.name_prefix}-webapp-logs"
  }
}

data "aws_iam_policy_document" "ec2_assume_role" {
  statement {
    sid     = "AllowEC2AssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ec2_web" {
  name               = "${local.name_prefix}-ec2-web-role"
  description        = "Least-privilege role for private web EC2 instances (SSM + scoped CloudWatch + S3 release read)"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume_role.json

  tags = {
    Name = "${local.name_prefix}-ec2-web-role"
  }
}

# Enables keyless, IAM-audited shell access via AWS Systems Manager Session Manager
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ec2_web.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# Minimal CloudWatch Logs permissions scoped strictly to this project's log group
data "aws_iam_policy_document" "cloudwatch_logs_minimal" {
  statement {
    sid    = "ScopedCloudWatchLogShipping"
    effect = "Allow"

    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]

    resources = [
      aws_cloudwatch_log_group.webapp.arn,
      "${aws_cloudwatch_log_group.webapp.arn}:*",
    ]
  }
}

resource "aws_iam_role_policy" "cloudwatch_logs_minimal" {
  name   = "${local.name_prefix}-cw-logs-minimal"
  role   = aws_iam_role.ec2_web.id
  policy = data.aws_iam_policy_document.cloudwatch_logs_minimal.json
}

# Read-only access scoped strictly to versioned application release bundles in S3
data "aws_iam_policy_document" "s3_artifact_read" {
  statement {
    sid    = "ScopedReleaseArtifactRead"
    effect = "Allow"

    actions = [
      "s3:GetObject",
    ]

    resources = [
      "${aws_s3_bucket.artifacts.arn}/releases/*",
    ]
  }
}

resource "aws_iam_role_policy" "s3_artifact_read" {
  name   = "${local.name_prefix}-s3-artifact-read"
  role   = aws_iam_role.ec2_web.id
  policy = data.aws_iam_policy_document.s3_artifact_read.json
}

resource "aws_iam_instance_profile" "ec2_web" {
  name = "${local.name_prefix}-ec2-web-profile"
  role = aws_iam_role.ec2_web.name

  tags = {
    Name = "${local.name_prefix}-ec2-web-profile"
  }
}
