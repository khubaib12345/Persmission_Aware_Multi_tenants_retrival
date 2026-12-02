/** Real seeded identities and tenant IDs verified against the live database. */
export const API = "http://127.0.0.1:8000";

export const TENANTS = {
  northstar: {
    id: "6155ceb1-1245-49bb-9742-1050e9e426ae",
    name: "Northstar Financial Group",
    admin: "user009@northstar-finance.example.test",
    admin2: "user019@northstar-finance.example.test",
    employee: "user001@northstar-finance.example.test",
    manager: "user002@northstar-finance.example.test",
    hr: "user003@northstar-finance.example.test",
    finance: "user004@northstar-finance.example.test",
    engineering: "user005@northstar-finance.example.test",
  },
  cedar: {
    id: "aa1a1073-5be7-45b3-ab0a-61cdde05294e",
    name: "Cedarline Health Network",
    admin: "user007@cedar-health.example.test",
    employee: "user009@cedar-health.example.test",
  },
  atlas: {
    id: "836a315e-6377-45eb-8f0b-de3819794d30",
    name: "AtlasWorks Software",
    admin: "user019@atlas-software.example.test",
  },
} as const;

export const NORTHSTAR_DOCS = {
  public: {
    id: "9d195014-3ceb-41ce-917a-e953b9cf0cef",
    title: "Northstar Financial Group — Retail Banking Policy 01",
    classification: "PUBLIC_INTERNAL",
  },
  internal: {
    id: "6a3d1c0a-3556-4b95-9782-b7c2fcf53266",
    title: "Northstar Financial Group — Commercial Lending Standard Operating Procedure 02",
    classification: "INTERNAL",
  },
  confidential: {
    id: "30fe9bc0-8a1e-49d9-b710-1d018b2c24d3",
    title: "Northstar Financial Group — Risk Management Quarterly Report 03",
    classification: "CONFIDENTIAL",
    allowedRoles: "EXECUTIVE, FINANCE, MANAGER, TENANT_ADMIN",
  },
  restricted: {
    id: "5b6d4a20-2f9e-4d6c-b5fc-e0a9cc7883ac",
    title:
      "Northstar Financial Group — Commercial Lending Standard Operating Procedure 12",
    classification: "RESTRICTED",
    allowedRoles: "EXECUTIVE, TENANT_ADMIN",
  },
} as const;

export const FOREIGN_DOC = {
  atlas: {
    id: "0a469a90-70ad-4f34-984a-78e32eb282dc",
    title: "AtlasWorks Software — Product Delivery Quarterly Report 03",
    tenant: "AtlasWorks Software",
  },
  cedar: {
    id: "3bb60bf4-9f67-4453-adff-ce10badd400f",
    title: "Cedarline Health Network — Billing Business Continuity Plan 08",
    tenant: "Cedarline Health Network",
  },
} as const;

export const SUSPENDED_USER = "user001@atlas-software.example.test";
