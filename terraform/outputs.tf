# ==============================================================================
# Key Architecture Outputs & Operational Helper Commands
# ==============================================================================

output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = aws_lb.web.dns_name
}

output "alb_url" {
  description = "HTTP URL to access the CloudOps Incident & SLA Platform."
  value       = "http://${aws_lb.web.dns_name}"
}

output "alb_health_url" {
  description = "HTTP URL for the ALB /health liveness JSON endpoint."
  value       = "http://${aws_lb.web.dns_name}/health"
}

output "alb_ready_url" {
  description = "HTTP URL for the deep /ready database and schema readiness endpoint."
  value       = "http://${aws_lb.web.dns_name}/ready"
}

output "vpc_id" {
  description = "ID of the custom VPC."
  value       = aws_vpc.main.id
}

output "public_subnet_ids" {
  description = "IDs of the 2 public subnets."
  value       = aws_subnet.public[*].id
}

output "private_app_subnet_ids" {
  description = "IDs of the 2 private application subnets."
  value       = aws_subnet.private_app[*].id
}

output "private_db_subnet_ids" {
  description = "IDs of the 2 private database subnets."
  value       = aws_subnet.private_db[*].id
}

output "nat_gateway_public_ip" {
  description = "Elastic IP of the NAT Gateway (null when enable_nat_gateway = false)."
  value       = var.enable_nat_gateway ? aws_eip.nat[0].public_ip : null
}

output "artifact_s3_bucket" {
  description = "Private encrypted S3 bucket storing versioned application release bundles."
  value       = aws_s3_bucket.artifacts.id
}

output "autoscaling_group_name" {
  description = "Name of the web tier Auto Scaling Group."
  value       = aws_autoscaling_group.web.name
}

output "launch_template_id" {
  description = "ID of the EC2 Launch Template."
  value       = aws_launch_template.web.id
}

output "rds_endpoint" {
  description = "Private RDS MySQL endpoint (host:port)."
  value       = aws_db_instance.mysql.endpoint
}

output "rds_address" {
  description = "Private RDS MySQL hostname."
  value       = aws_db_instance.mysql.address
}

output "rds_port" {
  description = "RDS MySQL port."
  value       = aws_db_instance.mysql.port
}

output "cloudwatch_log_group_name" {
  description = "CloudWatch Log Group provisioned for the web tier."
  value       = aws_cloudwatch_log_group.webapp.name
}

output "ssm_list_instances_command" {
  description = "AWS CLI command to discover running private EC2 instance IDs for SSM Session Manager."
  value       = "aws ec2 describe-instances --region ${var.aws_region} --filters \"Name=tag:Name,Values=${local.name_prefix}-web\" \"Name=instance-state-name,Values=running\" --query \"Reservations[].Instances[].[InstanceId,Placement.AvailabilityZone,PrivateIpAddress]\" --output table"
}
