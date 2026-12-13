# SentinelOps on AWS (Terraform)

One `terraform apply` creates a working, monitored fleet in `il-central-1` (Tel Aviv):

```
                        internet
                           │ 443 / 80
                ┌──────────▼───────────┐        Parameter Store
   admin IP ───►│ control plane        │──put──► /sentinelops/join-token
   (dashboard)  │ Caddy (Let's Encrypt)│        (SecureString)
                │ Docker Compose:      │              │ get
                │  PostgreSQL · API ·  │              ▼
                │  dashboard           │◄─HTTPS── web-1, web-2
                │ + its own agent      │  agents   (nginx + agent, self-enrolled)
                └──────────────────────┘
```

| Resource | Why |
|---|---|
| VPC, one public subnet, internet gateway | Isolated network. No NAT gateway, which would cost ~$35/month by itself |
| Control plane (t3.small, Elastic IP) | Runs the platform and Caddy; `https://<ip>.sslip.io` gets a real Let's Encrypt certificate without a domain |
| Web servers (t3.micro × 2) | nginx + agent. They self-enroll into the `web` group with a join token |
| SSM Parameter Store | Hands the join token to the web servers encrypted. It never touches Terraform state, user data or git |
| IAM roles | SSM Session Manager (shell access with no SSH), plus write-only (control plane) / read-only (web) access to the join token |
| AWS Budget | Email at 80% of the monthly budget and when the forecast exceeds it |

## Security model

- **No SSH and no key pairs.** Shell access goes through SSM Session Manager, which is IAM-authorized and logged.
- **IMDSv2 required** on every instance. This blocks credential theft through SSRF.
- **Encrypted EBS volumes.**
- **Caddy splits access:**
  - `/api/agent/*` and `/api/install.sh` are public: agents authenticate with tokens.
  - The dashboard and the management API answer **only `admin_cidr`**. They require a sign-in too; the network limit is a second layer.
  - The first admin's password is generated on the instance and kept in SSM Parameter Store: `terraform output admin_password_command` prints the command that reads it.
- **Database password:** generated on the instance at first boot. It is never in Terraform.

## Deploy

Prerequisites:
- An AWS account with **il-central-1 enabled** (Account → AWS Regions).
- The AWS CLI configured (`aws configure`, an IAM user rather than root).
- Terraform ≥ 1.6.

```powershell
cd infra/aws
Copy-Item terraform.tfvars.example terraform.tfvars
# edit: admin_cidr = "<your IP>/32" (curl https://checkip.amazonaws.com), alert_email
terraform init
terraform plan      # review what will be created
terraform apply
```

The first boot takes about **10–15 minutes**: Docker builds the images on the instance,
then Caddy obtains the certificate and the web servers enroll. Then open the
`dashboard_url` output.

Follow the bootstrap:

```powershell
aws ssm start-session --region il-central-1 --target <control_plane_instance_id>
sudo tail -f /var/log/sentinelops-bootstrap.log
```

(Session Manager needs the AWS CLI [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html).)

## Demo: restart nginx from the dashboard

The web servers install the agent with `--allow-restart nginx`, so their agents offer it.
The dashboard still allows nothing until an admin says so:

1. Sign in (`terraform output admin_password_command` prints the command that reads the
   password), open **web-1 → Recovery**, tick *Allow recovery actions on this server*, add
   *Restart a service* `nginx.service`, and **Save**.
2. Break it on purpose (Session Manager):
   ```powershell
   aws ssm start-session --region il-central-1 --target <one of: terraform output web_instance_ids>
   sudo systemctl stop nginx
   ```
3. Within a minute the alert "nginx.service: service is down" opens, with an incident
   pinned. It has a **Restart nginx.service** button. Confirm it.
4. Within one report cycle (15 s) the history shows *Done*, `nginx.service is now active`,
   and the alert resolves itself. The audit log (filter *Recovery*) shows who asked, the
   agent taking it and the result.

To check that the permission is exactly as narrow as intended, on the web server:
`sudo -u sentinel-agent systemctl --no-ask-password stop nginx` is refused
(only `restart` is allowed), and so is `... restart ssh`.

## Cost

Rough on-demand prices; check the AWS pricing pages for your region.

| Item | ~ USD / month when running 24/7 |
|---|---|
| t3.small + 2 × t3.micro | ~30 |
| 3 public IPv4 addresses | ~11 |
| 40 GB gp3 | ~3 |
| **Total** | **~45**, paid from Free Tier credits on a new account |

To save credits, stop the instances when you are not using them (EC2 → Instances →
Stop) or tear everything down:

```powershell
terraform destroy
```

## Your IP changed?

Update `admin_cidr` in `terraform.tfvars` and run `terraform apply`. The control plane is
re-created (its user data changes), and the Elastic IP, hostname and URL stay the same.
