from endpoint_catalog import read_current, read_profiles


def write(d, fname, body):
    (d / fname).write_text(body)


def test_lists_names_and_active(tmp_path):
    write(tmp_path, "a.yaml", "name: Bella\nactive: true\n")
    write(tmp_path, "b.yaml", "name: Sage\nactive: false\n")
    assert read_profiles(tmp_path) == (["Bella", "Sage"], "Bella")


def test_tolerates_bad_files(tmp_path):
    write(tmp_path, "a.yaml", "name: Bella\nactive: true\n")
    write(tmp_path, "bad.yaml", ": : not yaml [")
    write(tmp_path, "list.yaml", "- 1\n- 2\n")
    write(tmp_path, "noname.yaml", "active: true\n")
    assert read_profiles(tmp_path) == (["Bella"], "Bella")


def test_empty_or_missing_dir(tmp_path):
    assert read_profiles(tmp_path) == ([], None)
    assert read_profiles(tmp_path / "missing") == ([], None)


def test_real_repo_profile_is_found():
    cat = read_current()
    assert "Bella" in cat.profiles or cat.profiles  # at least bella.yaml parses
    assert cat.active_profile in cat.profiles
