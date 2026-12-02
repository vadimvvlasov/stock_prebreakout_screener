import screener


def test_version_is_non_empty_string():
    assert isinstance(screener.__version__, str)
    assert screener.__version__
