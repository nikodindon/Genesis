def test_genesis_package_imports():
    import genesis

    assert genesis.__version__ == "0.1.0"
