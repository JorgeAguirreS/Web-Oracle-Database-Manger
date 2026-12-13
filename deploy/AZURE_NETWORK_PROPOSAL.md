# Azure inbound rules — approved and applied 2026-12-13

The user explicitly approved both rules. They have been applied and read back with
the exact names, priorities, protocol, source, destination and ports below. Existing
rules were unchanged. The proposal and rollback commands are retained for audit;
do not rerun creation during ordinary application redeployment.

Read-only inspection on 2026-12-13 confirmed:

- Enabled subscription: Azure for Students.
- Resource group: `rg-base-de-datos`; VM: `vm-base-de-datos` (running, westus2).
- NIC: `vm-base-de-datos852`; private address: `172.16.0.4`.
- Public IP resource: `vm-base-de-datos-ip`, Standard, static IPv4 `20.114.41.39`.
- No DNS label on the public IP resource.
- NIC NSG: `vm-base-de-datos-nsg`; no subnet NSG.
- Existing custom inbound rules: SSH/22 at priority 300; source-restricted
  pgAdmin/8080 at 310; source-restricted PostgreSQL/5001 at 320.
- Effective Internet traffic to 80/443 is denied by the default inbound deny.
- VPS UFW is inactive. Oracle/1521, API/8000 and staging/8443 bind only to localhost.

The following exact changes were applied after explicit approval. Priorities 330
and 340 and these rule names were unused at the pre-change inspection.

```powershell
az network nsg rule create --resource-group rg-base-de-datos --nsg-name vm-base-de-datos-nsg --name OracleManager-HTTP-ACME --priority 330 --direction Inbound --access Allow --protocol Tcp --source-address-prefixes Internet --source-port-ranges '*' --destination-address-prefixes 172.16.0.4/32 --destination-port-ranges 80 --description 'Oracle Manager ACME HTTP-01 and HTTPS redirect only'
az network nsg rule create --resource-group rg-base-de-datos --nsg-name vm-base-de-datos-nsg --name OracleManager-HTTPS --priority 340 --direction Inbound --access Allow --protocol Tcp --source-address-prefixes Internet --source-port-ranges '*' --destination-address-prefixes 172.16.0.4/32 --destination-port-ranges 443 --description 'Oracle Manager HTTPS'
```

These rules target this VM's private IPv4 address. They do not open 1521, 8000 or
8443, modify existing rules, change the public IP, resize resources, or alter UFW.
Port 80 must serve only ACME challenges and HTTPS redirects. Do not serve the
application over HTTP. Port 443 must use the publicly trusted certificate before
the production site is enabled. Oracle and API bindings must remain localhost-only.

After approval, recheck rule names/priorities, create only these two rules, inspect
effective NSG rules again, then verify ACME issuance and HTTPS externally.
General deployment approval does not establish that certificate issuance succeeded.

To withdraw only these additions, after checking they are still the app's rules:

```powershell
az network nsg rule delete --resource-group rg-base-de-datos --nsg-name vm-base-de-datos-nsg --name OracleManager-HTTP-ACME
az network nsg rule delete --resource-group rg-base-de-datos --nsg-name vm-base-de-datos-nsg --name OracleManager-HTTPS
```

Preserve existing SSH and other workloads. Only the two approved inbound rules
were added; no other Azure resources were modified.
