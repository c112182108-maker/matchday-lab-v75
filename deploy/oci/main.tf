terraform {
  required_version = ">= 1.5.0, < 2.0.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "7.32.0"
    }
  }
}

# Resource Manager populates these from the stack and authenticates its jobs.
variable "tenancy_ocid" { type = string }
variable "compartment_ocid" { type = string }
variable "region" { type = string }
provider "oci" { region = var.region }

variable "free_capacity_confirmed" {
  type        = bool
  default     = false
  description = "Only enable after checking Free Tier, home region and remaining Always Free capacity (1 A1 OCPU, 6 GB RAM, 50 GB disk)."
}

variable "ad_number" {
  type    = number
  default = 1
  validation {
    condition     = contains([1, 2, 3], var.ad_number)
    error_message = "Use AD 1, 2 or 3 in the home region."
  }
}

variable "ssh_public_key" {
  type        = string
  default     = ""
  description = "Optional OpenSSH public key for ubuntu. Never paste a private key."
  validation {
    condition     = var.ssh_public_key == "" || can(regex("^ssh-(ed25519|rsa) [A-Za-z0-9+/=]+( [^\\r\\n]*)?$", trimspace(var.ssh_public_key)))
    error_message = "Supply a single public key or leave blank."
  }
}

variable "admin_ipv4" {
  type        = string
  default     = ""
  description = "Optional single administrator IPv4 without subnet suffix. SSH stays closed by default."
  validation {
    condition     = var.admin_ipv4 == "" || can(cidrnetmask("${var.admin_ipv4}/32"))
    error_message = "Enter one IPv4 address or leave blank."
  }
}

data "oci_identity_region_subscriptions" "regions" { tenancy_id = var.tenancy_ocid }
data "oci_identity_availability_domains" "ads" { compartment_id = var.tenancy_ocid }
data "oci_core_images" "ubuntu" {
  compartment_id   = var.compartment_ocid
  operating_system = "Canonical Ubuntu"
  shape            = local.shape
  state            = "AVAILABLE"
  sort_by          = "TIMECREATED"
  sort_order       = "DESC"
}

locals {
  name  = "matchday-v77-free"
  shape = "VM.Standard.A1.Flex"
  images = [for image in data.oci_core_images.ubuntu.images : image.id
  if(image.compartment_id == null || image.compartment_id == "") && startswith(image.display_name, "Canonical-Ubuntu-24.04-")]
  home = one([for r in data.oci_identity_region_subscriptions.regions.region_subscriptions : r.region_name if r.is_home_region])
}

resource "oci_core_vcn" "site" {
  compartment_id = var.compartment_ocid
  display_name   = local.name
  cidr_blocks    = ["10.77.0.0/16"]
  lifecycle {
    precondition {
      condition     = var.free_capacity_confirmed && var.region == local.home
      error_message = "Stop. Check the remaining Always Free allowance and select your home region."
    }
    precondition {
      condition     = var.ad_number <= length(data.oci_identity_availability_domains.ads.availability_domains) && length(local.images) > 0
      error_message = "No such AD or no compatible Ubuntu platform image. Do not substitute a paid shape."
    }
    precondition {
      condition     = var.admin_ipv4 == "" || var.ssh_public_key != ""
      error_message = "SSH requires a public key."
    }
  }
}

resource "oci_core_internet_gateway" "site" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.site.id
  display_name   = local.name
  enabled        = true
}

resource "oci_core_route_table" "site" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.site.id
  display_name   = local.name
  route_rules {
    network_entity_id = oci_core_internet_gateway.site.id
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
  }
}

resource "oci_core_security_list" "site" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.site.id
  display_name   = local.name
  dynamic "ingress_security_rules" {
    for_each = var.admin_ipv4 == "" ? [80, 443] : [80, 443, 22]
    content {
      protocol = "6"
      source   = ingress_security_rules.value == 22 ? "${var.admin_ipv4}/32" : "0.0.0.0/0"
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }
  egress_security_rules {
    destination = "0.0.0.0/0"
    protocol    = "all"
  }
}

resource "oci_core_subnet" "site" {
  compartment_id    = var.compartment_ocid
  display_name      = local.name
  cidr_block        = "10.77.1.0/24"
  vcn_id            = oci_core_vcn.site.id
  route_table_id    = oci_core_route_table.site.id
  security_list_ids = [oci_core_security_list.site.id]
}

resource "oci_core_instance" "site" {
  compartment_id      = var.compartment_ocid
  availability_domain = try(data.oci_identity_availability_domains.ads.availability_domains[var.ad_number - 1].name, null)
  display_name        = local.name
  shape               = local.shape
  shape_config {
    ocpus         = 1
    memory_in_gbs = 6
  }
  source_details {
    source_type             = "image"
    source_id               = try(local.images[0], null)
    boot_volume_size_in_gbs = 50
    boot_volume_vpus_per_gb = 10
  }
  create_vnic_details {
    subnet_id        = oci_core_subnet.site.id
    assign_public_ip = true
  }
  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }
  metadata = merge({
    user_data = filebase64("${path.module}/bootstrap.sh")
  }, var.ssh_public_key == "" ? {} : { ssh_authorized_keys = trimspace(var.ssh_public_key) })
  lifecycle {
    # A new Ubuntu image must not replace a healthy server on the next plan.
    ignore_changes = [source_details[0].source_id]
  }
}

output "site_url" {
  description = "Candidate URL only. Wait for cloud-init, then check /api/ready."
  value       = "https://matchday-${replace(oci_core_instance.site.public_ip, ".", "-")}.sslip.io"
}
