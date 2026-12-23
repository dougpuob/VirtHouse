packer {
  required_plugins {
    qemu = {
      version = "= 1.1.8"
      source  = "github.com/hashicorp/qemu"
    }
  }
}
variable "parent" { type = string }
variable "name" { type = string }
variable "linked" { type = bool }
variable "fail" { type = bool }

source "qemu" "fixture" {
  disk_image       = true
  use_backing_file = var.linked
  iso_url          = var.parent
  iso_checksum     = "none"
  output_directory = var.name
  vm_name          = "disk.qcow2"
  format           = "qcow2"
  disk_size        = "16M"
  accelerator      = "tcg"
  headless         = true
  disable_vnc      = true
  communicator     = "none"
  boot_wait        = "2s"
  shutdown_timeout = "8s"
  qemuargs         = [["-nic", "none"]]
}

build {
  sources = ["source.qemu.fixture"]
  provisioner "shell-local" {
    inline = [var.fail ? "echo forced-stage-failure && exit 1" : "echo stage-complete"]
  }
}
