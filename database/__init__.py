"""Persistence layer: SQLAlchemy models, async session factory, and repositories.

All database access from the rest of the app should go through a repository
in `database.repositories` - never raw sessions/queries outside this package.
"""
