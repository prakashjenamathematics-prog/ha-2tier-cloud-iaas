# ==============================================================================
# Strict Security Group Chaining: alb-sg -> web-sg -> db-sg
# Zero public SSH (port 22) exposure; remote administration uses AWS SSM.
# ==============================================================================

# ------------------------------------------------------------------------------
# 1. Application Load Balancer Security Group (alb-sg)
# ------------------------------------------------------------------------------

resource "aws_security_group" "alb" {
  name        = "${local.name_prefix}-alb-sg"
  description = "Allows inbound HTTP from Internet and forwards HTTP strictly to web-sg"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-alb-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "alb_http_in" {
  security_group_id = aws_security_group.alb.id
  description       = "Allow inbound HTTP (80) from Internet"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = var.allowed_alb_ingress_cidr
}

resource "aws_vpc_security_group_egress_rule" "alb_to_web_http" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Forward HTTP (80) exclusively to web tier security group"
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
  referenced_security_group_id = aws_security_group.web.id
}

# ------------------------------------------------------------------------------
# 2. Private Web Tier Security Group (web-sg)
# ------------------------------------------------------------------------------

resource "aws_security_group" "web" {
  name        = "${local.name_prefix}-web-sg"
  description = "Allows inbound HTTP only from alb-sg; no SSH port 22 rules"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-web-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "web_from_alb_http" {
  security_group_id            = aws_security_group.web.id
  description                  = "Allow inbound HTTP (80) exclusively from alb-sg"
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
  referenced_security_group_id = aws_security_group.alb.id
}

resource "aws_vpc_security_group_egress_rule" "web_to_db_mysql" {
  security_group_id            = aws_security_group.web.id
  description                  = "Allow outbound MySQL (3306) exclusively to db-sg"
  ip_protocol                  = "tcp"
  from_port                    = 3306
  to_port                      = 3306
  referenced_security_group_id = aws_security_group.db.id
}

resource "aws_vpc_security_group_egress_rule" "web_https_out" {
  security_group_id = aws_security_group.web.id
  description       = "Allow outbound HTTPS (443) for SSM Session Manager, CloudWatch, PyPI, and OS security updates"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "web_http_out" {
  security_group_id = aws_security_group.web.id
  description       = "Allow outbound HTTP (80) for Ubuntu EC2 APT package mirrors"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

# ------------------------------------------------------------------------------
# 3. Private Database Tier Security Group (db-sg)
# ------------------------------------------------------------------------------

resource "aws_security_group" "db" {
  name        = "${local.name_prefix}-db-sg"
  description = "Allows inbound MySQL (3306) exclusively from web-sg; zero outbound rules"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-db-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "db_from_web_mysql" {
  security_group_id            = aws_security_group.db.id
  description                  = "Allow inbound MySQL (3306) exclusively from web-sg"
  ip_protocol                  = "tcp"
  from_port                    = 3306
  to_port                      = 3306
  referenced_security_group_id = aws_security_group.web.id
}
