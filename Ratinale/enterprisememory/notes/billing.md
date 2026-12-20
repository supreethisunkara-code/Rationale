Title: Billing database
Author: Priya Nair
Date: 2023-08-14

- Decision: Use Postgres instead of MongoDB for the billing service.
- Reason: We need transactions and strict schemas.
- Update: after moving billing to Postgres, reconciliation errors dropped 40%.