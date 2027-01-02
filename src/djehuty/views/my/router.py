"""Collect the routes under ``/my``."""

from fastapi import APIRouter, Depends

from djehuty.views.my.collections import router as collections_router
from djehuty.views.my.dashboard import router as dashboard_router
from djehuty.views.my.datasets import router as datasets_router
from djehuty.views.my.dependencies import request_parameters
from djehuty.views.my.physical_samples import router as physical_samples_router
from djehuty.views.my.private_links import router as private_links_router
from djehuty.views.my.profile import router as profile_router
from djehuty.views.my.sessions import router as sessions_router

router = APIRouter(tags=["My"], dependencies=[Depends(request_parameters)])
router.include_router(dashboard_router)
router.include_router(sessions_router)
router.include_router(profile_router)
router.include_router(datasets_router)
router.include_router(collections_router)
router.include_router(private_links_router)
router.include_router(physical_samples_router)
