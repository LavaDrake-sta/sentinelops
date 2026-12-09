terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Local state is fine for a one-person project. For a team: an S3 backend with
  # state locking, so two people never apply at the same time.
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "terraform"
      Repo      = "github.com/LavaDrake-sta/sentinelops"
    }
  }
}
