# Instance roles. Both get AmazonSSMManagedInstanceCore (shell via Session Manager:
# no SSH port, no key pairs, every session logged). Beyond that, least privilege:
# the control plane may only *write* the join token, the web servers may only *read* it.

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  admin_password_parameter_arn = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${aws_ssm_parameter.admin_password.name}"
  join_token_parameter_arn     = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${aws_ssm_parameter.join_token.name}"
}

# The join token is created at runtime by the control plane (through its own API) and
# handed to the web servers through Parameter Store, encrypted - it never appears in
# Terraform state, user data or the repository. Terraform only owns the parameter's
# lifecycle, so `terraform destroy` removes it.
resource "aws_ssm_parameter" "join_token" {
  name        = "/${var.project}/join-token"
  description = "SentinelOps group join token, written by the control plane at boot"
  type        = "SecureString"
  value       = "pending"

  lifecycle {
    ignore_changes = [value]
  }
}

# The first admin's password: generated on the control plane at boot, written here
# encrypted, read by you with `terraform output admin_password_command`.
resource "aws_ssm_parameter" "admin_password" {
  name        = "/${var.project}/admin-password"
  description = "SentinelOps first admin password, written by the control plane at boot"
  type        = "SecureString"
  value       = "pending"

  lifecycle {
    ignore_changes = [value]
  }
}

# --- control plane ---------------------------------------------------------------

resource "aws_iam_role" "control_plane" {
  name               = "${var.project}-control-plane"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "control_plane_ssm" {
  role       = aws_iam_role.control_plane.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "write_join_token" {
  statement {
    actions   = ["ssm:PutParameter"]
    resources = [local.join_token_parameter_arn, local.admin_password_parameter_arn]
  }
}

resource "aws_iam_role_policy" "control_plane_join_token" {
  name   = "write-join-token"
  role   = aws_iam_role.control_plane.id
  policy = data.aws_iam_policy_document.write_join_token.json
}

resource "aws_iam_instance_profile" "control_plane" {
  name = "${var.project}-control-plane"
  role = aws_iam_role.control_plane.name
}

# --- web servers -----------------------------------------------------------------

resource "aws_iam_role" "web" {
  name               = "${var.project}-web"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "web_ssm" {
  role       = aws_iam_role.web.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "read_join_token" {
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [local.join_token_parameter_arn]
  }
}

resource "aws_iam_role_policy" "web_join_token" {
  name   = "read-join-token"
  role   = aws_iam_role.web.id
  policy = data.aws_iam_policy_document.read_join_token.json
}

resource "aws_iam_instance_profile" "web" {
  name = "${var.project}-web"
  role = aws_iam_role.web.name
}
