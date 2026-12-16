"""Depositor UI routes (``/my/*``) on the new FastAPI stack.

Mounted but not served until the ``my`` route group is registered.
"""

from fastapi import APIRouter, Depends

from djehuty.views.my.dashboard import router as dashboard_router
from djehuty.views.my.dependencies import request_parameters

router = APIRouter(tags=["My"], dependencies=[Depends(request_parameters)])
router.include_router(dashboard_router)
