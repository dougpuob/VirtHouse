import pytest

from virthouse.build.errors import BuildError
from virthouse.build import build_passwords
from virthouse.config.packer_templates import get_template


def test_private_passwords_only_in_install_copy(build_passwords):
    from virthouse.build.build_passwords import bind_build_passwords

    source = get_template("windows-11")
    result = bind_build_passwords(source)
    assert result.password == build_passwords["windows_setup"]
    assert result.password in result.floppy_files["Autounattend.xml"]
    assert result.password not in source.model_dump_json()
    assert result.cd_files == result.floppy_files


def test_private_password_file_required_for_covered_templates():
    source = get_template("windows-11")
    path = build_passwords.PASSWORD_FILE
    path.chmod(0o644)
    with pytest.raises(BuildError, match="chmod 600"):
        build_passwords.bind_build_passwords(source)
    path.unlink()
    with pytest.raises(BuildError, match="Configure build"):
        build_passwords.bind_build_passwords(source)
    linux = get_template("ubuntu-24.04-desktop").model_copy(update={"password": ""})
    assert build_passwords.bind_build_passwords(linux) is linux


@pytest.mark.parametrize("variant", ["desktop", "server"])
def test_private_ubuntu_install_settings(variant, build_passwords):
    from virthouse.build.build_passwords import bind_build_passwords

    source = get_template(f"ubuntu-24.04-{variant}")
    result = bind_build_passwords(source)
    assert result.password == build_passwords["ubuntu_login"]
    assert result.password in result.shutdown_command
    assert build_passwords["ubuntu_hash"] in result.user_data
    assert result.password not in source.model_dump_json()
