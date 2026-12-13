# Ubuntu 24.04 LTS, the latest image Canonical publishes for this region.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

# A fixed public IP for the control plane, so its hostname (and TLS certificate)
# survives stop/start.
resource "aws_eip" "control_plane" {
  domain = "vpc"
  tags   = { Name = "${var.project}-control-plane" }
}

locals {
  # sslip.io resolves 1-2-3-4.sslip.io to 1.2.3.4: a real public hostname (and so a real
  # Let's Encrypt certificate) without buying a domain.
  domain  = "${replace(aws_eip.control_plane.public_ip, ".", "-")}.sslip.io"
  api_url = "https://${local.domain}"

  instance_defaults = {
    # IMDSv2 only: blocks the SSRF-to-credentials attack on the metadata service.
    http_tokens = "required"
  }
}

resource "aws_instance" "control_plane" {
  ami                    = data.aws_ssm_parameter.ubuntu.value
  instance_type          = var.control_plane_instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.control_plane.id]
  iam_instance_profile   = aws_iam_instance_profile.control_plane.name

  user_data_replace_on_change = true
  user_data = templatefile("${path.module}/templates/control-plane.sh.tftpl", {
    domain                   = local.domain
    api_url                  = local.api_url
    admin_cidr               = var.admin_cidr
    git_ref                  = var.git_ref
    region                   = var.region
    join_token_parameter     = aws_ssm_parameter.join_token.name
    admin_email              = coalesce(var.admin_email, var.alert_email)
    admin_password_parameter = aws_ssm_parameter.admin_password.name
    web_server_count         = var.web_server_count
  })

  metadata_options {
    http_tokens = local.instance_defaults.http_tokens
  }

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
    encrypted   = true
  }

  tags = { Name = "${var.project}-control-plane", Role = "control-plane" }
}

resource "aws_eip_association" "control_plane" {
  instance_id   = aws_instance.control_plane.id
  allocation_id = aws_eip.control_plane.id
}

resource "aws_instance" "web" {
  count = var.web_server_count

  ami                    = data.aws_ssm_parameter.ubuntu.value
  instance_type          = var.web_instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.web.name

  user_data_replace_on_change = true
  user_data = templatefile("${path.module}/templates/web.sh.tftpl", {
    api_url              = local.api_url
    region               = var.region
    join_token_parameter = aws_ssm_parameter.join_token.name
    server_index         = count.index + 1
  })

  metadata_options {
    http_tokens = local.instance_defaults.http_tokens
  }

  root_block_device {
    volume_size = 10
    volume_type = "gp3"
    encrypted   = true
  }

  tags = { Name = "${var.project}-web-${count.index + 1}", Role = "web" }

  # The web servers poll for the join token, so ordering is not strictly needed;
  # starting after the control plane just shortens their wait.
  depends_on = [aws_eip_association.control_plane]
}
