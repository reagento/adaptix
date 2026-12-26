def pytest_make_parametrize_id(config, val, argname):
    return str(val)
