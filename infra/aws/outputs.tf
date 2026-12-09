output "dashboard_url" {
  description = "Open from the admin network only. The first boot takes ~10 minutes (image builds + certificate)."
  value       = local.api_url
}

output "control_plane_instance_id" {
  value = aws_instance.control_plane.id
}

output "web_instance_ids" {
  value = aws_instance.web[*].id
}

output "shell_access" {
  description = "Shell on any instance, without SSH (needs the AWS CLI Session Manager plugin)."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.control_plane.id}"
}

output "bootstrap_log" {
  description = "Follow the control plane's first boot from an SSM session."
  value       = "sudo tail -f /var/log/sentinelops-bootstrap.log"
}

output "web_demo_urls" {
  value = [for ip in aws_instance.web[*].public_ip : "http://${ip}"]
}
