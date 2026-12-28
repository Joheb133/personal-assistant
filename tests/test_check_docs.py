from scripts.check_docs import check


def test_local_links_and_duplicate_heading_fragments(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "Guide one.md").write_text("# A test!\n## A test!\n")
    page = tmp_path / "README.md"
    page.write_text("[ok](docs/Guide%20one.md#a-test-1) [remote](https://example.org)")
    assert check(tmp_path) == (1, [])
    page.write_text("[bad](docs/Guide%20one.md#gone) [missing](none) [escape](../)")
    total, errors = check(tmp_path)
    assert total == len(errors) == 3
