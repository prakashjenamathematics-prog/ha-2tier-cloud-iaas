# ==============================================================================
# Core Project & Region Variables
# ==============================================================================

variable "project_name" {
  description = "Short project identifier used as a resource naming prefix (max 20 chars for ALB limits)."
  type        = string
  default     = "ha-2tier-cloud-iaas"

  validation {
    condition     = length(var.project_name) <= 20 && can(regex("^[a-z0-9-]+$", var.project_name))
    error_message = "project_name must be <= 20 characters and contain only lowercase letters, digits, and hyphens."
  }
}

variable "environment" {
  description = "Deployment environment label (e.g., dev, staging, prod)."
  type        = string
  default     = "prod"

  validation {
    condition     = length(var.environment) <= 8 && can(regex("^[a-z0-9-]+$", var.environment))
    error_message = "environment must be <= 8 characters and contain only lowercase letters, digits, and hyphens."
  }
}

variable "aws_region" {
  description = "AWS region to deploy the 2-tier architecture."
  type        = string
  default     = "ap-south-1"
}

# ==============================================================================
# Networking Variables
# ==============================================================================

variable "vpc_cidr" {
  description = "CIDR block for the custom VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "Two Availability Zones for multi-AZ high availability."
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b"]

  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Exactly 2 availability zones must be provided."
  }
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for the 2 public subnets (ALB and NAT Gateway)."
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]

  validation {
    condition     = length(var.public_subnet_cidrs) == 2
    error_message = "Exactly 2 public subnet CIDRs must be provided."
  }
}

variable "private_app_subnet_cidrs" {
  description = "CIDR blocks for the 2 private application subnets (EC2 web tier)."
  type        = list(string)
  default     = ["10.0.11.0/24", "10.0.12.0/24"]

  validation {
    condition     = length(var.private_app_subnet_cidrs) == 2
    error_message = "Exactly 2 private application subnet CIDRs must be provided."
  }
}

variable "private_db_subnet_cidrs" {
  description = "CIDR blocks for the 2 isolated private database subnets (RDS MySQL)."
  type        = list(string)
  default     = ["10.0.21.0/24", "10.0.22.0/24"]

  validation {
    condition     = length(var.private_db_subnet_cidrs) == 2
    error_message = "Exactly 2 private database subnet CIDRs must be provided."
  }
}

variable "enable_nat_gateway" {
  description = "Provision a NAT Gateway in the first public subnet for private EC2 outbound internet access (OS updates, SSM, S3)."
  type        = bool
  default     = true
}

variable "allowed_alb_ingress_cidr" {
  description = "CIDR allowed to reach the public ALB over HTTP (80). Restrict to your IP/32 for private networks."
  type        = string
  default     = "0.0.0.0/0"
}

# ==============================================================================
# Compute, Application Secrets & Observability Variables
# ==============================================================================

variable "instance_type" {
  description = "EC2 instance type for the Auto Scaling web tier."
  type        = string
  default     = "t3.micro"
}

variable "asg_min_size" {
  description = "Minimum number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 2
}

variable "asg_desired_capacity" {
  description = "Desired number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 2
}

variable "asg_max_size" {
  description = "Maximum number of EC2 instances in the Auto Scaling Group."
  type        = number
  default     = 3
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days."
  type        = number
  default     = 14
}

variable "app_secret_key" {
  description = "Shared secret key (min 32 chars) for stateless multi-AZ Flask session signing. Supply via TF_VAR_app_secret_key."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.app_secret_key) >= 32
    error_message = "app_secret_key must be at least 32 characters long."
  }
}

variable "initial_admin_email" {
  description = "Email address for the initial RBAC Admin account created on first schema boot."
  type        = string
  default     = "admin@cloudops.internal"
}

variable "initial_admin_password" {
  description = "Initial password (min 8 chars) for the first RBAC Admin account. Supply via TF_VAR_initial_admin_password."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.initial_admin_password) >= 8
    error_message = "initial_admin_password must be at least 8 characters long."
  }
}

# ==============================================================================
# Database Variables (RDS MySQL 8.0)
# ==============================================================================

variable "db_instance_class" {
  description = "RDS instance class (db.t3.micro is AWS Free Tier eligible)."
  type        = string
  default     = "db.t3.micro"
}

variable "db_allocated_storage" {
  description = "Initial RDS gp3 storage size in GiB."
  type        = number
  default     = 20
}

variable "db_name" {
  description = "Initial MySQL database name created in RDS."
  type        = string
  default     = "webappdb"
}

variable "db_username" {
  description = "Master username for RDS MySQL."
  type        = string
  default     = "appadmin"
}

variable "db_password" {
  description = "Master password for RDS MySQL. Supply via TF_VAR_db_password or gitignored terraform.tfvars."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.db_password) >= 8 && length(var.db_password) <= 41 && !can(regex("[/@\"\\s]", var.db_password))
    error_message = "db_password must be 8-41 characters and cannot contain '/', '@', '\"', or whitespace."
  }
}

variable "db_multi_az" {
  description = "Enable Multi-AZ standby for RDS MySQL (false keeps Free Tier eligibility; set true for production HA)."
  type        = bool
  default     = false
}

variable "db_skip_final_snapshot" {
  description = "Skip final snapshot during terraform destroy (set false for production databases)."
  type        = bool
  default     = true
}

variable "db_deletion_protection" {
  description = "Enable RDS deletion protection (set true for production databases)."
  type        = bool
  default     = false
}
