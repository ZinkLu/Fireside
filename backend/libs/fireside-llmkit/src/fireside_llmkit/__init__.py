"""Model provider plumbing: failure classification, retries, concurrency limits, SDK clients and the models.dev catalog.

Import the submodules directly. This package imports none of them, so a caller that only needs ``retry`` or
``limiter`` does not load httpx, pydantic-ai or the provider SDKs.
"""
