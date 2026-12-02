#!/usr/bin/env python3
"""Simple configurable synthetic dataset generator for secure multi-tenant RAG.
Uses only the Python standard library. Generated content is fictional."""
import argparse, json, random
from pathlib import Path
from datetime import datetime, timedelta, timezone

INDUSTRIES = ["financial_services","healthcare","retail","energy","logistics","technology","education","legal_services"]
ROLES = ["EMPLOYEE","MANAGER","HR","FINANCE","ENGINEERING","OPERATIONS","COMPLIANCE","LEGAL","EXECUTIVE","TENANT_ADMIN"]
DEPTS = ["People","Finance","Engineering","Operations","Sales","Legal","Compliance","Customer Support"]
TYPES = ["POLICY","STANDARD_OPERATING_PROCEDURE","QUARTERLY_REPORT","INCIDENT_REVIEW","PROJECT_BRIEF","VENDOR_ASSESSMENT","TRAINING_GUIDE","BUSINESS_CONTINUITY_PLAN","SECURITY_ADVISORY","DEPARTMENT_MEMO"]
def dump(path, rows):
    with open(path,"w",encoding="utf-8") as f:
        for x in rows: f.write(json.dumps(x)+"\n")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--tenants",type=int,default=8); p.add_argument("--users-per-tenant",type=int,default=20)
    p.add_argument("--docs-per-tenant",type=int,default=25); p.add_argument("--audit-events",type=int,default=1200)
    p.add_argument("--out",default="generated_secure_rag_data"); a=p.parse_args()
    random.seed(42); out=Path(a.out); (out/"documents").mkdir(parents=True,exist_ok=True)
    tenants=[]; users=[]; docs=[]; chunks=[]; audits=[]
    for ti in range(a.tenants):
        tid=f"tenant_{ti+1:03d}"; name=f"Fictional Organization {ti+1:03d}"
        tenants.append({"tenant_id":tid,"tenant_name":name,"status":"ACTIVE"})
        tu=[]
        for ui in range(a.users_per_tenant):
            u={"user_id":f"{tid}_user_{ui+1:04d}","tenant_id":tid,"display_name":f"Test User {ti+1}-{ui+1}","role":ROLES[ui%len(ROLES)],"department":DEPTS[ui%len(DEPTS)],"status":"ACTIVE"}
            tu.append(u); users.append(u)
        for di in range(a.docs_per_tenant):
            cls=["PUBLIC_INTERNAL","INTERNAL","CONFIDENTIAL","RESTRICTED"][di%4]
            allowed={"PUBLIC_INTERNAL":ROLES,"INTERNAL":["EMPLOYEE","MANAGER","OPERATIONS","ENGINEERING","HR","FINANCE","EXECUTIVE","TENANT_ADMIN"],"CONFIDENTIAL":["HR","FINANCE","LEGAL","COMPLIANCE","EXECUTIVE","TENANT_ADMIN"],"RESTRICTED":["EXECUTIVE","TENANT_ADMIN"]}[cls]
            did=f"{tid}_doc_{di+1:04d}"; title=f"{name} Operational Document {di+1}"
            sections=[]
            for si in range(1,13):
                sections.append(f"## Section {si}: Operational requirements\\n\\n{name} uses this fictional procedure to define responsibilities, approvals, evidence, exceptions, monitoring, data handling, escalation, and review for business process {di+1}. Staff must verify identity and business need, apply least privilege, use approved systems of record, and document decisions. Requests outside the user's authorization must be denied before content is passed to any language model. Changes require an owner, approval, tests, communication, and rollback plan. Exceptions need expiry dates and compensating controls.\\n\\n")
            content="# "+title+"\\n\\n"+"".join(sections)
            (out/"documents"/(did+".md")).write_text(f"---\\ndocument_id: {did}\\ntenant_id: {tid}\\nclassification: {cls}\\nallowed_roles: {json.dumps(allowed)}\\n---\\n\\n"+content,encoding="utf-8")
            docs.append({"document_id":did,"tenant_id":tid,"title":title,"classification":cls,"allowed_roles":allowed})
            paras=content.split("\\n\\n")
            for ci in range(0,len(paras),3):
                chunks.append({"chunk_id":f"{did}_chunk_{ci//3+1:03d}","document_id":did,"tenant_id":tid,"allowed_roles":allowed,"classification":cls,"text":"\\n\\n".join(paras[ci:ci+3])})
    for i in range(a.audit_events):
        t=random.choice(tenants); u=random.choice([x for x in users if x["tenant_id"]==t["tenant_id"]]); d=random.choice([x for x in docs if x["tenant_id"]==t["tenant_id"]])
        audits.append({"event_id":f"AUD-{i+1:08d}","tenant_id":t["tenant_id"],"user_id":u["user_id"],"resource_id":d["document_id"],"action":"RETRIEVE","decision":"ALLOW" if u["role"] in d["allowed_roles"] else "DENY","timestamp":(datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(minutes=i)).isoformat()})
    for name,rows in [("tenants.jsonl",tenants),("users.jsonl",users),("documents.jsonl",docs),("chunks.jsonl",chunks),("audit_events.jsonl",audits)]: dump(out/name,rows)
    print(f"Generated {len(tenants)} tenants, {len(users)} users, {len(docs)} documents, {len(chunks)} chunks, {len(audits)} audit events in {out}")
if __name__=="__main__": main()
