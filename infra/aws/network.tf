# A small dedicated VPC with one public subnet.
# No NAT gateway on purpose: it costs ~$35/month on its own. The instances have public
# IPs for outbound traffic (apt, GitHub, PyPI), but nothing listens on them except
# Caddy on the control plane. There is no SSH anywhere: shell access is via SSM.

data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project}-vpc" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.project}-igw" }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 1)
  availability_zone       = data.aws_availability_zones.available.names[0]
  map_public_ip_on_launch = true

  tags = { Name = "${var.project}-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${var.project}-public" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# --- Security groups -------------------------------------------------------------

resource "aws_security_group" "control_plane" {
  name        = "${var.project}-control-plane"
  description = "Caddy (HTTPS) in front of the SentinelOps platform"
  vpc_id      = aws_vpc.main.id

  # 80 is needed for the Let's Encrypt HTTP-01 challenge and redirects to 443.
  # Both are open to everyone, but Caddy only serves the *agent* endpoints publicly
  # (token-authenticated); the dashboard and management API answer only admin_cidr.
  ingress {
    description = "HTTP (ACME challenge, redirect to HTTPS)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project}-control-plane" }
}

resource "aws_security_group" "web" {
  name        = "${var.project}-web"
  description = "Monitored demo web servers"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "Demo site, only from the admin network"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = [var.admin_cidr]
  }

  egress {
    description = "All outbound (agent -> API over HTTPS, package installs)"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project}-web" }
}
