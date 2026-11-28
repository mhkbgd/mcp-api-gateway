# Writing policies

`config/policies.yaml` is the only thing standing between users and the gateway's upstream credentials (the
gateway is a deputy), so it is reviewed like code and tested in CI.

```yaml
version: 1
default: deny            # the schema rejects anything else
strict: true             # globs that match zero tools are errors (false = warnings)

principals:              # reusable named groups
  pet_readers:
    roles: ["Pets.Reader", "Pets.Admin"]      # Entra app roles (preferred)
    groups: ["<group object id>"]            # Entra group object IDs
    users: ["<user oid>"]                    # individual users (break-glass)

rules:
  - id: pets-read
    description: "Pet readers can read pets"
    principals: [pet_readers]     # or "*" for any authenticated caller
    effect: allow                 # allow | deny
    api: petstore                 # api id, or "*"
    endpoints:
      - { method: GET, path: "/pet/**" }
    # tools: ["petstore__get_*"]  # alternative: globs on final tool names
```

## Semantics

1. A named principal group matches if **any** of its roles, groups or users match.
2. A rule applies to a tool when a principal matches, `api` matches, and the tool matches **any** of `tools`
   or `endpoints`. A rule with neither applies to every tool in the API.
3. **An explicit deny wins.** Without a matching allow, the call is denied.
4. Rules match the operation's **method and path template** (`/pet/{petId}`), never the concrete URL, so
   path parameter values cannot bypass a rule.
5. Unknown principal groups, unknown APIs, duplicate rule IDs and globs that match nothing are validation errors.

Path globs: `*` matches exactly one segment, `**` matches any number of segments (including none).

## Enforcement

- `tools/list` only returns tools the caller is allowed to call. This is for usability, not security.
- `tools/call` re-evaluates the policy on **every** call. A forbidden tool and a non-existent tool return the same
  error (`Unknown tool: <name>`), so existence isn't leaked. The audit record tells `deny` from `not_found`.
- Role changes take effect with the user's next access token (Entra tokens live 60 to 90 minutes).
- Prefer **app roles** over groups. Entra omits the `groups` claim for users in more than 200 groups (overage).
  The gateway then treats groups as empty and logs a warning. Assign groups to app roles instead.

## Testing

Every change must keep `tests/policy_cases/*.yaml` green:

```yaml
- { principal: { roles: [Pets.Reader] }, tool: petstore__get_pet, expected: allow, rule_ids: [pets-read] }
- { principal: { roles: [Pets.Reader] }, tool: petstore__add_pet, expected: deny }
```

Explain access from the CLI:

```bash
uv run mcp-gateway explain --roles Pets.Reader
uv run mcp-gateway explain --roles Pets.Admin --tool petstore__delete_pet
```

## Policy explorer (web)

Users with one of `gateway.admin_roles` (default `["Gateway.Admin"]`) get a **Policy explorer** link on the
landing page (`/admin`). It is read-only and shows:

- **Check access:** pick roles, enter group or user object IDs, and see every tool's decision with the rules
  behind it. It uses the same engine as `/mcp` and `mcp-gateway explain`.
- **Rules:** effect, who, API, which endpoints or tools each rule covers, and how many tools it applies to.
- **Principal groups:** the roles, groups and users behind each named group.

Policies are still changed only through pull requests to `config/policies.yaml`.
