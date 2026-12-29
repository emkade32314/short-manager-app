from shortmanager import versions


def test_new_file_keeps_the_previous_one_and_both_can_be_swapped(tmp_path):
    current, before = tmp_path / "szablon.mogrt", tmp_path / "szablon-poprzedni.mogrt"
    assert versions.back(current, before) is False
    versions.put(current, before, b"A")
    assert current.read_bytes() == b"A" and not before.exists()
    versions.put(current, before, b"B")
    assert (current.read_bytes(), before.read_bytes()) == (b"B", b"A")
    assert versions.back(current, before) and (current.read_bytes(), before.read_bytes()) == (b"A", b"B")
    assert versions.back(current, before) and current.read_bytes() == b"B"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["szablon-poprzedni.mogrt", "szablon.mogrt"]


def test_back_when_the_current_file_is_gone(tmp_path):
    current, before = tmp_path / "a", tmp_path / "b"
    before.write_bytes(b"A")
    assert versions.back(current, before) and current.read_bytes() == b"A" and not before.exists()
