"""
Layer B: industry modules.

The platform (core) never imports a specific industry. Each module is a
Django app that registers one object implementing `IndustryModule`; the
platform finds it through `modules.registry`. The full contract (dataset
schema, validators, processing, dashboard spec, metric definitions) is
filled in from M3 onwards. See docs/ARCHITECTURE.md section 3.
"""
