"""List and fetch Packer Creating-form templates from disk."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from virthouse.config.packer_templates import (
    PackerTemplate,
    PackerTemplateError,
    get_template,
    list_templates,
)

router = APIRouter(prefix="/packer/templates", tags=["packer-templates"])


@router.get("", response_model=list[PackerTemplate])
async def list_packer_templates() -> list[PackerTemplate]:
    """Return every Packer template under config/packer-templates/."""
    return list_templates()


@router.get("/{template_id}", response_model=PackerTemplate)
async def get_packer_template(template_id: str) -> PackerTemplate:
    """Return one Packer template by id."""
    try:
        return get_template(template_id)
    except PackerTemplateError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
