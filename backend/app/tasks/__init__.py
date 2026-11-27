"""
Background tasks package for NetSphere AI.
"""
from app.core.celery_app import celery_app

__all__ = ["celery_app"]