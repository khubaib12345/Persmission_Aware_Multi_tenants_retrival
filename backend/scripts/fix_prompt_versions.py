import os
os.environ.setdefault("DATABASE_URL","postgresql+psycopg://securerag:securerag_dev_password@localhost:55432/securerag")
from app.db.session import admin_transaction
from app.models.evaluation import PromptVersion
from app.services.prompts import SYSTEM_PROMPT_V2_ORIGINAL, SYSTEM_PROMPT_V3, _content_hash
from sqlalchemy import select

with admin_transaction() as session:
    v2 = session.execute(select(PromptVersion).where(PromptVersion.name=="rag_system", PromptVersion.version=="v2")).scalar_one_or_none()
    if v2 is not None:
        v2.template = SYSTEM_PROMPT_V2_ORIGINAL
        v2.content_hash = _content_hash(SYSTEM_PROMPT_V2_ORIGINAL)
        v2.status = "ARCHIVED"
        v2.is_active = False
        v2.notes = "Defective V2 prompt preserved as historical evidence."
    v3 = session.execute(select(PromptVersion).where(PromptVersion.name=="rag_system", PromptVersion.version=="v3")).scalar_one_or_none()
    if v3 is None:
        v3 = PromptVersion(name="rag_system", version="v3", template=SYSTEM_PROMPT_V3, variables=["context"], model_config_json={"temperature":0.1,"max_output_tokens":900}, is_active=True, status="ACTIVE", author="system", content_hash=_content_hash(SYSTEM_PROMPT_V3), notes="Corrected prompt.")
        session.add(v3)
        session.flush()
    else:
        v3.template = SYSTEM_PROMPT_V3
        v3.content_hash = _content_hash(SYSTEM_PROMPT_V3)
        v3.status = "ACTIVE"
        v3.is_active = True
    for row in session.execute(select(PromptVersion).where(PromptVersion.name=="rag_system")).scalars().all():
        row.is_active = row.version == "v3"
        row.status = "ACTIVE" if row.version == "v3" else "ARCHIVED"
    session.flush()
    print("done")