def test_package_imports():
    import spi.analytics, spi.filters, spi.matching, spi.models, spi.config  # noqa: F401
    import spi.sources.polymarket, spi.sources.statz  # noqa: F401
