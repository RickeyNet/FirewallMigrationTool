# NAT conversion for FortiGate sources — design

Status: design only. No code exists for this yet; every file marked **new** below
is to be created by the jobs in [section 11](#11-implementation-jobs).

Covers TODO.md Tier 1 items "NAT conversion" and "Policy NAT linkage" for the two
FortiGate source tools:

- `FortiGateToFTDTool` (target: Cisco FTD managed by FDM, REST API)
- `FortiGateToPaloAltoTool` (target: PAN-OS, XML API)

Today NAT is dropped. `FortiGateToFTDTool/unsupported_report.py` lists
`firewall vip`, `firewall vipgrp`, `firewall ippool`, `firewall central-snat-map`
and "firewall policy (nat enable)" under NOT CONVERTED. A policy whose `dstaddr`
is a VIP is worse off than that: `PolicyConverter._create_network_objects`
filters the VIP name out ("no converted object") and the rule is then skipped
fail-closed, so the published service gets neither a NAT rule nor an access rule.

## 1. Scope

In scope (version 1):

| FortiGate source | Meaning |
|---|---|
| `firewall vip`, `type static-nat`, `portforward disable` | static 1:1 destination NAT |
| `firewall vip`, `type static-nat`, `portforward enable` | port forward (TCP / UDP) |
| `firewall vipgrp` | only as a way to reach its member VIPs from a policy |
| `firewall ippool` | source NAT pool (`overload`, `one-to-one`) |
| `firewall policy` with `nat enable`, no `ippool` | interface PAT on the egress interface |
| `firewall policy` with `nat enable`, `ippool enable`, `poolname` | source NAT to a pool |

Out of scope, reported instead (section 7): central NAT (`firewall central-snat-map`,
`system settings` → `central-nat enable`), VIP types other than `static-nat`
(`load-balance`, `server-load-balance`, `dns-translation`, `fqdn`, `access-proxy`),
SCTP / ICMP port forwards, IPv6 (`vip6`, `ippool6`, `policy6`, NAT46/NAT64),
`fixed-port-range` and `port-block-allocation` pools (approximated), `fixedport`.

"Central NAT off" is the supported mode. When central NAT is on, FortiOS ignores
the per-policy `nat` flag, so the converter must **not** create source NAT rules
from policies; VIPs are still converted (FortiOS applies them as destination NAT
in both modes).

**How central NAT is detected.** Central NAT counts as on when
`firewall_central-snat-map` holds at least one entry. That is the only signal
the converter depends on. `config system settings` → `set central-nat enable`
would be the direct signal, but no existing code reads a `system_settings` key
and the repository holds no real parsed configuration that shows the key or its
shape, so it is unconfirmed. It is therefore read only as an optional extra
"on" signal and never as proof that central NAT is off: a missing, empty or
unexpectedly shaped `system_settings` changes nothing. Read it as tolerantly as
`special_interface_names` in `common.py` reads `system_ha` (a plain mapping, a
list holding the mapping, or a list of single-key wrappers). The case the
fallback misses, central NAT on with an empty `central-snat-map`, creates no
wrong rules in practice: in that mode FortiOS removes the per-policy `nat`
setting, so the policies carry no `nat enable` to convert.

## 2. Input: the parsed FortiGate YAML

Keys follow the convention documented at the top of `unsupported_report.py`
(config path joined with underscores, hyphens kept; table sections are lists of
`{NAME: {props}}`; read entries with `first_item` from `common.py`).

| Key | Fields read |
|---|---|
| `firewall_vip` | `type`, `extip`, `mappedip`, `extintf`, `portforward`, `protocol`, `extport`, `mappedport`, `status`, `src-filter`, `srcintf-filter`, `nat-source-vip`, `comment` |
| `firewall_vipgrp` | `member`, `interface` |
| `firewall_ippool` | `type`, `startip`, `endip`, `source-startip`, `source-endip`, `comments` |
| `firewall_policy` | `status`, `action`, `srcintf`, `dstintf`, `srcaddr`, `dstaddr`, `service`, `nat`, `ippool`, `poolname`, `fixedport`, `name` |
| `firewall_central-snat-map` | presence of at least one entry: the central NAT signal (turns policy source NAT off) |
| `system_settings` (unconfirmed key, optional) | `central-nat`; `enable` also turns policy source NAT off, anything else is ignored (section 1) |
| `system_interface` | `ip` of the VIP's `extintf`, to recognise "VIP on the interface address" |

Field values are normalised the way `PolicyConverter._normalize_to_list` already
does (a scalar or a list becomes a list of strings). `extip` / `mappedip` may be
a single address or `a.b.c.d-a.b.c.e`.

## 3. Architecture

Three new modules; nothing existing is restructured.

```
FortiGateToFTDTool/nat_intent.py        new  vendor-neutral: FortiGate -> NatIntent records + report
FortiGateToFTDTool/nat_converter.py     new  NatIntent -> FDM payloads   (class NatConverter)
FortiGateToPaloAltoTool/pa_nat_converter.py  new  NatIntent -> PAN-OS rules (class PANatConverter)
```

`nat_intent.py` lives beside `unsupported_report.py` and is shared the same way:
`pa_converter.py` already adds the sibling `FortiGateToFTDTool` folder to
`sys.path` to import `find_unsupported_sections`. It imports only `first_item`
from `common.py`, so it is safe for both tools. It must be added to
`build_profiles.json` wherever the module `unsupported_report` is listed.

### 3.1 `NatIntent` records

`nat_intent.build_nat_intents(fg_config) -> (intents, report)` returns plain
dicts (JSON-serialisable, so tests can compare them directly):

```python
# kind == "static_vip"
{"kind": "static_vip", "name": "web-vip", "ext": "203.0.113.10", "mapped": "10.0.0.10",
 "ext_intf": "wan1",            # "any" allowed
 "ext_is_interface_ip": False,  # extip is 0.0.0.0 or equals the extintf address
 "real_intfs": ["dmz"],         # dstintf of every enabled policy whose dstaddr uses this VIP
 "ext_intfs_from_policies": ["wan1"],
 "used_by_policies": ["12"]}

# kind == "port_forward": the same, plus
{"protocol": "tcp", "ext_port": "8443", "mapped_port": "443"}

# kind == "interface_pat"   (one per enabled accept policy with nat enable, no pool)
{"kind": "interface_pat", "policy_id": "5", "policy_name": "lan-out",
 "src_intfs": ["lan"], "dst_intfs": ["wan1"], "src_addrs": ["LAN_NET"], "dst_addrs": ["all"]}

# kind == "pool_snat": the same, plus
{"pool": "pool1", "pool_type": "overload", "start": "198.51.100.5", "end": "198.51.100.9"}
```

Order of `intents`: VIPs in `firewall_vip` order, then policy intents in
`firewall_policy` order. Both target converters keep that order.

Rules of `build_nat_intents`:

1. A VIP produces an intent even when no policy uses it (it is then reported as
   "unused", section 7) — the FortiGate answers ARP for it either way.
2. A `port_forward` whose `extport` is a range: if `mappedport` is the same-size
   range and it spans at most 10 ports, emit one intent per port; otherwise report.
3. A policy produces a source NAT intent only if `status` is not `disable`,
   `action` is `accept`, `nat` is `enable`, and central NAT is off.
4. `vipgrp` names in `dstaddr` expand to their member VIPs when computing
   `real_intfs` / `used_by_policies`.
5. Identical source NAT intents (same interfaces, addresses and pool) from
   different policies are merged; the merged record keeps every policy id.

### 3.2 Linkage to the access rules ("Policy NAT linkage")

A policy that has a VIP in `dstaddr` must keep working. The two targets look at
different addresses when they evaluate the rule:

| | Access rule matches | So the VIP name in `dstaddr` becomes |
|---|---|---|
| FTD | the **real** (post-DNAT) address and port | the VIP's *real* object |
| PAN-OS | the **pre-NAT** address and port, post-NAT zone | the VIP's *external* object; the service becomes the external port when `extport != mappedport` |

Both NAT converters therefore expose:

- `get_vip_address_mapping() -> Dict[str, str]` — sanitized VIP name → name of
  the object the access rule must reference.
- `get_vipgrp_members() -> Dict[str, List[str]]` — sanitized vipgrp name → those
  object names.

FTD wiring in `fortigate_converter.py`: the VIP mapping is merged into
`address_ref_mapping` (built from `AddressConverter.get_address_name_mapping`
and `AddressGroupConverter.get_group_name_mapping`) and the vipgrp members are passed as the
`address_group_members` argument of `PolicyConverter.set_split_services` (an
existing parameter that `main` does not pass today). `PolicyConverter._create_network_objects` then resolves VIPs with no
change of its own. This means the NAT converter must run **before** the policy
converter and after the address, service and interface converters.

PAN-OS wiring in `pa_converter.py`: the VIP mapping is merged into
`address_name_map` (from `PAAddressConverter.get_name_map`) before that map is
passed to `PAPolicyConverter.set_split_services`. The `PAPolicyConverter` object
itself is constructed early in `main`, with the other converters, and only
receives the map through that call, so the merge must come before the call, not
before construction; `PAPolicyConverter._resolve_addresses` then resolves it. `PANatConverter.get_vip_service_overrides() -> Dict[str, str]`
(sanitized VIP name → external-port service name) is applied in
`PAPolicyConverter.convert`: a rule whose destination contains such a VIP gets
that service in place of the policy's, and the swap is recorded in the NAT report.

A vipgrp name cannot go through `address_name_map`: that map gives one name per
name, and PAN-OS gets no address group for a vipgrp. The expansion is therefore
done in `PAPolicyConverter._resolve_addresses`:

- `PAPolicyConverter.set_split_services` gains an optional
  `vip_group_members: Optional[Dict[str, List[str]]] = None` argument; `main`
  passes `PANatConverter.get_vipgrp_members()` to it.
- In `_resolve_addresses`, after the skipped-address check and **before** the
  `address_name_map` / `address_group_name_map` lookups, a name found in
  `vip_group_members` (raw name first, then sanitized, like the other lookups)
  is replaced by its members' external object names, in member order, each
  added once. Those names are already final, so they are not looked up again.
- A vipgrp whose member list is empty (none of its VIPs was converted) is put in
  the returned `filtered` list, exactly like a skipped address, so the rule gets
  the existing "filtered reference" handling instead of a dangling name.
- For the service override, `PAPolicyConverter.convert` treats a member VIP of a
  vipgrp in the destination like that VIP named directly. It reads the group's
  member VIP names from `firewall_vipgrp` `member` in its own `fg_config`
  (sanitized), since `get_vipgrp_members` holds object names, not VIP names.

Without the argument (`None`) `_resolve_addresses` behaves as it does today.

## 4. Objects each rule needs, and name reuse

FortiGate VIPs and pools hold literal IPs and ports, not object names, so their
objects are always **generated**. Policy source and destination addresses are
existing objects and are always **reused by name**.

### 4.1 Reused names (policy `srcaddr` / `dstaddr`)

Resolved exactly like an access rule resolves them:

- FTD: `sanitize_name` (from `common.py`), then the merged mapping of
  `AddressConverter.get_address_name_mapping()` and
  `AddressGroupConverter.get_group_name_mapping()`; names in
  `AddressConverter.get_skipped_addresses()` are dropped; a flattened group
  expands to its members. `all` / `any` means "no source restriction".
  `NatConverter` takes these mappings in its constructor, the same arguments
  `PolicyConverter` takes.
- PAN-OS: `sanitize_name` from `pa_common.py`, then
  `PAAddressConverter.get_name_map()` plus the address-group name map, minus
  `PAAddressConverter.get_skipped_addresses()`.

If every source address of a policy was skipped by the address converter, no NAT
rule is emitted and the policy is reported (a rule with no source would
translate more than the FortiGate did).

Service objects from `service_converter.py` are **not** reused by NAT rules:
`ServiceConverter.get_service_name_mapping()` describes policy services, and a
VIP's ports are not policy services. Only the naming rules are shared (below).

### 4.2 Generated objects

| For | FTD object (appended to `{base}_address_objects.json` / `{base}_service_objects.json`) | PAN-OS object (appended to `{base}_address_objects.json` / `{base}_service_objects.json`) |
|---|---|---|
| VIP real address | `networkobject`, `HOST` or `RANGE`, name `<vip>_real` | address `ip-netmask` (`/32`) or `ip-range`, name `<vip>_real` |
| VIP external address | `networkobject`, `HOST` or `RANGE`, name `<vip>_ext` (omitted when `ext_is_interface_ip`) | same, name `<vip>_ext` |
| Port-forward real port | `tcpportobject` / `udpportobject`, single port, name `<vip>_<PROTO>_<mappedport>` | not needed (`translated-port` is a number) |
| Port-forward external port | `tcpportobject` / `udpportobject`, single port, name `<vip>_<PROTO>_<extport>` | service, name `<vip>_<PROTO>_<extport>` |
| IP pool | `networkobject`, `HOST` when `startip == endip`, else `RANGE`, name `<pool>` | address `ip-netmask` or `ip-range`, name `<pool>` |

`<vip>` and `<pool>` are `sanitize_name(...)` of the FortiGate name. Every
generated name then goes through `dedupe_name` (`common.py`; `dedup_name` in
`pa_common.py`) with a `used_names` dict **seeded with every name already in the
converted address objects, address groups, service objects and service groups**,
so a pool called `LAN` cannot collide with an address called `LAN`. The object
dicts have exactly the shape `AddressConverter.convert` and
`ServiceConverter.convert` produce (`name`, `description`, `type`, `subType`,
`value`; `name`, `type`, `port`), so the existing importer phases create them
and the existing cleanup deletes them with no change.

Each VIP gets its own `_real` object even when two VIPs share a mapped address:
object NAT is defined per original-network object, and two port forwards to one
server need two object NAT rules.

Generated objects are merged into the output lists in `fortigate_converter.py`
the way `RouteConverter.generated_network_objects` already is (append if the
name is not present).

## 5. Mapping to Cisco FTD (FDM API)

Checked against Cisco's FDM API reference (`developer.cisco.com/docs/ftd-api-reference/latest/`,
pages `addobjectnatrule`, `addmanualnatrule`, `getobjectnatrulecontainerlist`,
`getmanualnatrulecontainerlist`) on 2026-12-22.

### 5.1 Endpoints

| Purpose | Method and path (under `/api/fdm/v6`, the client's `base_url`) |
|---|---|
| List object NAT containers | `GET /policy/objectnatpolicies` |
| Create object NAT rule | `POST /policy/objectnatpolicies/{parentId}/objectnatrules` |
| List manual NAT containers | `GET /policy/manualnatpolicies` |
| Create manual NAT rule | `POST /policy/manualnatpolicies/{parentId}/manualnatrules` |
| Update / delete | `PUT` / `DELETE` on `.../objectnatrules/{objId}` and `.../manualnatrules/{objId}` |

`parentId` is the id of the NAT rule container. It is **not** hard-coded: the
importer reads it with the two `GET` calls. Both `POST`s take an optional `at`
query parameter (position; omitted = append). Neither call is allowed on the
standby unit of an HA pair.

Object references inside a payload (`sourceInterface`, `originalNetwork`, ...)
carry `id`, `type`, `version`, `name`. The converter writes `name` and `type`
only; the importer fills in `id` and `version` before posting (section 9).

### 5.2 Which rule type

| Intent | FDM rule | Why |
|---|---|---|
| `static_vip` | object NAT, `natType: "STATIC"` | one address ↔ one address, bidirectional like a FortiGate static VIP |
| `port_forward` | object NAT, `natType: "STATIC"`, with ports | same, per port |
| `interface_pat` | manual NAT, `natType: "DYNAMIC"` | scoped to an interface pair and a source that may be a group; object NAT's `originalNetwork` cannot be a group |
| `pool_snat` | manual NAT, `natType: "DYNAMIC"` | same |

### 5.3 Payloads

Static VIP (`web-vip`: 203.0.113.10 → 10.0.0.10, `extintf wan1`, used towards `dmz`):

```json
{
  "name": "web-vip",
  "description": "FortiGate VIP web-vip",
  "sourceInterface":      {"name": "dmz",     "type": "physicalinterface"},
  "destinationInterface": {"name": "outside", "type": "physicalinterface"},
  "natType": "STATIC",
  "originalNetwork":   {"name": "web-vip_real", "type": "networkobject"},
  "translatedNetwork": {"name": "web-vip_ext",  "type": "networkobject"},
  "interfaceInTranslatedNetwork": false,
  "netToNet": false, "interfaceIPv6": false, "noProxyArp": false,
  "dns": false, "routeLookup": false,
  "enabled": true,
  "type": "objectnatrule"
}
```

Port forward adds (both ports must be the same protocol):

```json
  "originalPort":   {"name": "web-vip_TCP_443",  "type": "tcpportobject"},
  "translatedPort": {"name": "web-vip_TCP_8443", "type": "tcpportobject"}
```

Field rules for object NAT:

- `originalNetwork` is the **real** side (FDM names fields from the real host's
  point of view); it must be a `networkobject`, never a group.
- `sourceInterface` = the real-side interface: the single entry of `real_intfs`,
  mapped through `InterfaceConverter.get_interface_mapping()`. Zero or several
  entries → the field is omitted (any interface) and the rule is listed under
  "approximated".
- `destinationInterface` = `ext_intf` mapped the same way; `any` → omitted.
- `ext_is_interface_ip` → `"interfaceInTranslatedNetwork": true`, no
  `translatedNetwork`; `destinationInterface` is then required (if `ext_intf` is
  `any`, the intent is unmapped). Only valid for `port_forward`; a full static
  NAT of the interface address is unmapped.
- `netToNet` and `interfaceIPv6` are always `false` (Cisco: "not supported").
  `patOptions` is not sent (Cisco: "field to be ignored" on object NAT).
- `enabled` must be sent as `true`; its API default is `false`.
- `description` must not contain `;` (replace with `,`).
- Rule `name`: `sanitize_name(vip name)` through `dedupe_name` in a NAT-rule
  name space of its own.

Interface PAT (policy 5, `lan` → `wan1`, source `LAN_NET`):

```json
{
  "name": "NAT_5_lan-out",
  "description": "FortiGate policy 5 (nat enable)",
  "sourceInterface":      {"name": "inside",  "type": "physicalinterface"},
  "destinationInterface": {"name": "outside", "type": "physicalinterface"},
  "natType": "DYNAMIC",
  "originalSource": {"name": "LAN_NET", "type": "networkobject"},
  "interfaceInTranslatedSource": true,
  "interfaceInOriginalDestination": false,
  "unidirectional": false,
  "netToNet": false, "interfaceIPv6": false, "noProxyArp": false,
  "dns": false, "routeLookup": false,
  "enabled": true,
  "type": "manualnatrule"
}
```

Pool source NAT replaces `"interfaceInTranslatedSource": true` with:

| Pool | Fields |
|---|---|
| `overload`, one address | `"translatedSource": {"name": "<pool>", "type": "networkobject"}` (a `HOST` object → dynamic PAT to that address) |
| `overload`, range | `"patOptions": {"patPoolAddress": {"name": "<pool>", "type": "networkobject"}, "roundRobin": true, "type": "patoptions"}` |
| `one-to-one` | `"translatedSource": {"name": "<pool>", "type": "networkobject"}` (a `RANGE` object → dynamic NAT without port translation) |

Field rules for manual NAT:

- `originalSource` takes **one** object or group; a missing field means "any
  source". A policy with several source addresses yields one rule per resolved
  reference (`NAT_5_lan-out`, `NAT_5_lan-out_2`, ... through `dedupe_name`).
  The reference type is `networkobject` or `networkobjectgroup`, decided the way
  `PolicyConverter._create_network_objects` decides it.
- Interface pairs: one rule per (`src_intfs` × `dst_intfs`) pair; `any` omits
  the field.
- `translatedSource` accepts host or range objects only — which is all the pool
  objects of section 4.2 ever are.
- `unidirectional` may be `true` only on static rules; send `false`.
- The destination is **not** matched in version 1 (`originalDestination` is left
  out). Policies whose `dstaddr` is not `all` are listed under "approximated",
  and a policy *without* NAT that shares an interface pair and overlaps a source
  with a NAT policy is listed under "needs review" (its traffic would now be
  translated).
- Interface references may be `physicalinterface`, `subinterface`,
  `etherchannelinterface`, `vlaninterface` or a virtual tunnel interface. A
  bridge-group interface is not accepted: such intents are unmapped.

Two points to confirm on a device in job 12, because Cisco's pages do not state
them: the names and count of the manual NAT containers (a "before auto NAT" and
an "after auto NAT" container are expected), and that `patOptions.patPoolAddress`
is honoured on manual NAT. Until confirmed, range `overload` pools are also
listed under "approximated".

### 5.4 Order on the FTD

FDM evaluates manual NAT (before auto), then object NAT (static before dynamic,
ordered by the device), then manual NAT (after auto). Source NAT rules from
policies go into the **after-auto** manual container so a server with a static
VIP keeps its own address outbound, as on the FortiGate. If the device exposes a
single manual container, they go there and the importer prints one warning.
The after-auto container is recognised by "after" in its name; this is still
not confirmed on a device. When no name says "after", the importer guesses (the
last container not named "before", else the last listed) and prints a warning,
also with `-q`, that names the containers found and the one used. With `-v` it
always names the container used.
Within the container, rules keep `firewall_policy` order (posted in sequence
without `at`).

## 6. Mapping to PAN-OS

XPath (already in `PANOS_API_REFERENCE.md`, "Object XPaths"):
`/vsys/entry[@name='vsys1']/rulebase/nat/rules`. A new key
`"nat_rule": f"{_VSYS_BASE}/rulebase/nat/rules"` is added to `XPATHS` in
`panos_api_base.py`. The reference file has no NAT payload section yet; job 16
adds one with the XML below.

Zones come from `PAInterfaceConverter.get_zone_mapping()`, interfaces from
`PAInterfaceConverter.get_interface_mapping()`.

### 6.1 Rules

Static VIP — when exactly one real-side zone is known (`real_intfs` has one
entry), a bidirectional static rule:

```xml
<entry name="web-vip">
  <from><member>dmz</member></from>
  <to><member>untrust</member></to>
  <source><member>web-vip_real</member></source>
  <destination><member>any</member></destination>
  <service>any</service>
  <source-translation>
    <static-ip>
      <translated-address>web-vip_ext</translated-address>
      <bi-directional>yes</bi-directional>
    </static-ip>
  </source-translation>
  <description>FortiGate VIP web-vip</description>
</entry>
```

Otherwise (no or several real zones) an inbound-only destination NAT rule, and
the VIP is listed under "approximated" (the server's outbound traffic is not
translated to the VIP address):

```xml
<entry name="web-vip">
  <from><member>untrust</member></from>
  <to><member>untrust</member></to>
  <source><member>any</member></source>
  <destination><member>web-vip_ext</member></destination>
  <service>any</service>
  <destination-translation>
    <translated-address>web-vip_real</translated-address>
  </destination-translation>
</entry>
```

`to` is the zone of the **external** interface (PAN-OS looks the pre-NAT
destination up in the routing table). `ext_intf: any` → the zone is taken from
`ext_intfs_from_policies` when that has exactly one entry; otherwise unmapped.

Port forward — the destination NAT form with a service and a port:

```xml
  <service>web-vip_TCP_8443</service>
  <destination-translation>
    <translated-address>web-vip_real</translated-address>
    <translated-port>443</translated-port>
  </destination-translation>
```

`ext_is_interface_ip` → `<destination>` is the interface address taken from
`system_interface`, as a generated `<vip>_ext` object.

Interface PAT (one rule per policy and destination zone; sources and source
zones are member lists, so no per-address split is needed):

```xml
<entry name="NAT_5_lan-out">
  <from><member>trust</member></from>
  <to><member>untrust</member></to>
  <source><member>LAN_NET</member></source>
  <destination><member>any</member></destination>
  <service>any</service>
  <source-translation>
    <dynamic-ip-and-port>
      <interface-address><interface>ethernet1/1</interface></interface-address>
    </dynamic-ip-and-port>
  </source-translation>
  <description>FortiGate policy 5 (nat enable)</description>
</entry>
```

`<destination>` carries the policy's `dstaddr` (resolved names, VIPs excluded),
so PAN-OS source NAT is as narrow as the FortiGate's.

Pool source NAT:

| Pool | `<source-translation>` |
|---|---|
| `overload` | `<dynamic-ip-and-port><translated-address><member>POOL</member></translated-address></dynamic-ip-and-port>` |
| `one-to-one` | `<dynamic-ip><translated-address><member>POOL</member></translated-address></dynamic-ip>` |

### 6.2 JSON written by the converter

`{base}_nat_rules.json` is a list of dicts that `_build_nat_rule_xml` (new, in
`PANOSImporter`, beside `_build_security_rule_xml`) turns into the XML above:

```json
{"name": "NAT_5_lan-out", "from_zones": ["trust"], "to_zone": "untrust",
 "source": ["LAN_NET"], "destination": ["any"], "service": "any",
 "source_translation": {"type": "dynamic-ip-and-port", "interface": "ethernet1/1"},
 "destination_translation": null,
 "description": "FortiGate policy 5 (nat enable)"}
```

`source_translation.type` is one of `dynamic-ip-and-port`, `dynamic-ip`,
`static-ip`; it carries `interface`, or `translated_address` (plus
`bi_directional` for `static-ip`). `destination_translation` is `null` or
`{"translated_address": ..., "translated_port": ...}`. Names obey the PAN-OS
naming rules of `PANOS_API_REFERENCE.md` ("Naming Rules", 63 characters).

### 6.3 Order on PAN-OS

First match wins. The file is ordered: all VIP rules (VIP order), then source
NAT rules (policy order). `_import_objects` posts in file order, which keeps it.

## 7. What cannot be mapped, and how it is reported

Three lists, written by `nat_intent.py` and extended by the target converter:

- `unmapped` — no rule was created.
- `approximated` — a rule was created that behaves differently; says how.
- `needs_review` — nothing wrong with the rule itself, but a person must look.

| Case | List | Target |
|---|---|---|
| VIP `type` other than `static-nat` | unmapped | both |
| Port forward with `protocol` `sctp` or `icmp` | unmapped | both |
| Port-forward range wider than 10 ports, or with different-size ranges | unmapped | both |
| VIP with `src-filter` or `srcintf-filter` | approximated (filter dropped) | both |
| VIP with `status disable` | unmapped (listed as disabled) | both |
| VIP used by no enabled policy | needs_review | both |
| VIP whose real interface is unknown or ambiguous | approximated | both |
| VIP on the interface address without a port forward | unmapped | FTD |
| VIP `extintf any` with no single external zone | unmapped | PAN-OS |
| NAT on a bridge-group interface | unmapped | FTD |
| Interface or zone name not in the interface mapping (tunnels, SD-WAN zones) | unmapped | both |
| Pool `type` `fixed-port-range` / `port-block-allocation` | approximated (as `overload`) | both |
| Pool with `source-startip` / `source-endip` | approximated (restriction dropped) | both |
| `overload` pool that is a range | approximated until confirmed (section 5.3) | FTD |
| Policy with several `poolname` | approximated (first pool used) | both |
| Policy with `fixedport enable` | approximated (ports are translated) | both |
| Policy NAT with `dstaddr` other than `all` | approximated (destination not matched) | FTD |
| Non-NAT policy overlapping a NAT policy on the same interface pair | needs_review | FTD |
| Policy with `nat enable` and `status disable` | unmapped (listed as disabled) | both |
| Policy whose sources were all skipped by the address converter | unmapped | both |
| Central NAT on: every policy with `nat enable`, every `central-snat-map` entry | unmapped | both |
| Access-rule service replaced by the VIP's external port | needs_review | PAN-OS |
| IPv6 NAT (`vip6`, `ippool6`, NAT46 / NAT64) | not read at all; stays in the NOT CONVERTED block | both |

Each entry: `{"kind": ..., "name": ..., "policy_ids": [...], "reason": "one sentence a person can act on"}`.

Where it is shown:

1. Console, during conversion: one `Skipped:` / `Approximated:` line per entry,
   in the style of the other converters.
2. `{base}_nat_report.json`: `{"unmapped": [...], "approximated": [...], "needs_review": [...]}`.
3. `{base}_summary.json`: `conversion_summary.nat_rules` (counts per kind and per
   list) and `conversion_failures["nat_rules"]` = the `unmapped` list, so the
   existing `total_failures` figure includes them.
4. The NOT CONVERTED block (`print_not_converted` in `fortigate_converter.py` and
   `pa_converter.py`, and the GUI notice built from the same data):
   `find_unsupported_sections` gains an optional `converted` argument — a set of
   section names to leave out. The converters pass `{"firewall vip",
   "firewall vipgrp", "firewall ippool", "firewall policy (nat enable)"}` once
   their NAT converter runs; `firewall central-snat-map` is never in that set.
   The wording of the remaining entries does not change.

## 8. Output files

FTD (`fortigate_converter.py`, `{base}` = `--output`):

| File | Content |
|---|---|
| `{base}_object_nat_rules.json` | **new** — list of `objectnatrule` payloads |
| `{base}_manual_nat_rules.json` | **new** — list of `manualnatrule` payloads |
| `{base}_nat_report.json` | **new** — section 7 lists; never imported |
| `{base}_address_objects.json` | existing — generated NAT objects appended |
| `{base}_service_objects.json` | existing — generated NAT port objects appended |
| `{base}_summary.json` | existing — `nat_rules` block added |

PAN-OS (`pa_converter.py`):

| File | Content |
|---|---|
| `{base}_nat_rules.json` | **new** — list of NAT rule dicts (section 6.2) |
| `{base}_nat_report.json` | **new** — section 7 lists; never imported |
| `{base}_address_objects.json`, `{base}_service_objects.json` | existing — generated objects appended |
| `{base}_summary.json` | existing — `nat_rules` block added |

The rule files are always written, as `[]` when there is nothing to convert, like
the other output files. (`CiscoASAToPaloAltoTool/asa_converter.py` also writes a
`{basename}_nat_rules.json`, a raw dump for manual review; it belongs to a
different tool and is not touched.)

## 9. Import and cleanup order

### 9.1 FTD importer (`ftd_api_importer.py`)

Current full-import order in `main`: physical interfaces, subinterfaces
(physical parents), EtherChannels, subinterfaces (EtherChannel parents), bridge
groups, security zones, address objects, address groups, service objects,
service groups, static routes, access rules.

New order: ... service groups, static routes, **object NAT rules**, **manual NAT
rules**, access rules. NAT rules need interfaces, address objects and port
objects, all of which exist by then; access rules stay last, so an inbound
permit never exists without its translation.

New pieces:

- `FTDAPIClient.get_nat_container_ids()` — the two `GET`s of section 5.1 through
  `get_paged_items`; cached.
- `FTDAPIClient.resolve_nat_references(rule)` — the counterpart of
  `resolve_route_references`: interfaces through `get_interface_by_hardware_name`
  / `get_interface_by_name`, network objects through `get_network_object_by_name`
  (after `prefetch_network_object_cache`), groups and port objects through
  `find_object_by_name` on `/object/networkgroups`, `/object/tcpports`,
  `/object/udpports`. An unresolved reference fails that rule only.
- `FTDAPIClient.create_object_nat_rule(rule)` / `create_manual_nat_rule(rule)` —
  resolve, then `_create_api_object` with stat prefix `nat_rules` (new counters
  beside `routes_created` / `routes_failed`). `_create_api_object` already turns
  a duplicate-name 422 into an update or a skip, so an import that is restarted
  partway creates no duplicates.
- `import_object_nat_rules(client, filename, delay)` and
  `import_manual_nat_rules(client, filename, delay)`, shaped like
  `import_access_rules`.
- Flag `--only-nat-rules` (runs both phases), and `nat-rules` in the `--type`
  choices used with `--file`.
- **Old output folders**: `load_json_file` returns `None` for a missing file and
  the phase then counts as failed. A `{base}` converted before this feature has
  no NAT files, so in a full import the two NAT phases check the file first and
  print a skip line instead of failing. `--only-nat-rules` on a missing file
  still fails.
- `_FDM_ENDPOINTS` in `ftd_api_base.py` gains `/policy/objectnatpolicies` and
  `/policy/manualnatpolicies`, so `--validate-only` covers them.
- GUI: the FTD list of selective-import steps in `gui_app.py` (the
  `("rules", "Access Rules", "--only-rules")` list) gains
  `("nat-rules", "NAT Rules", "--only-nat-rules")` before the rules entry.

### 9.2 FTD cleanup (`ftd_api_cleanup.py`)

Reverse order: access rules, **NAT rules**, security zones, ..., port groups,
port objects, network groups, network objects. NAT rules must go before the
objects and interfaces they reference. New flag `--delete-nat-rules`, included
in `--delete-all`; it calls `delete_all_custom_objects` once per container on
`/policy/objectnatpolicies/{id}/objectnatrules` and
`/policy/manualnatpolicies/{id}/manualnatrules`.

### 9.3 PAN-OS importer and cleanup

`PANOSImporter.import_all` steps: zones, address objects, address groups,
service objects, service groups, static routes, **NAT rules**, security rules.
One new tuple: `("NAT rules", f"{input_basename}_nat_rules.json",
self._import_objects, XPATHS["nat_rule"], self._build_nat_rule_xml,
"nat_rules_created")`. `import_all` already skips a file that is not there, so
old output folders import as before.

`PANOSBulkDelete.delete_all`: `"nat_rule"` is inserted into `delete_order`
after `"security_rule"` and before `"service_group"`.

### 9.4 Conversion order

Both converters today run: interfaces, addresses, address groups, services,
service groups, policies, routes. NAT is inserted between service groups and
policies: it needs the name maps of the first five and feeds the policy
converter (section 3.2). Routes are unaffected.

## 10. Risks and decisions

- **Restart partway through an import** — covered by name-based duplicate
  handling in `_create_api_object` (FTD) and by `set` being a merge on PAN-OS
  (`PANOS_API_REFERENCE.md`, "`set` - Create or Merge").
- **Old data files** — section 9.1 (skip when absent) and 9.3.
- **Name collisions** between generated and converted objects — section 4.2.
- **Broader translation than the source** — never silent: section 7.
- **Unverified FDM details** — container names and `patOptions` on manual NAT;
  isolated in job 12, with the fallback of reporting the affected rules.
- Decision: no per-policy destination match on FTD in version 1. It keeps one
  policy to a handful of rules; the cost is the "needs review" list.
- Decision: NAT from disabled policies is not exported. Both targets could hold
  a disabled NAT rule, but the matching access rule is not imported either
  (`{base}_access_rules_disabled.json` is reference only).

## 11. Implementation jobs

Each job is meant to take about a quarter of an hour, lists every file it
touches, and ends at a line a test can check. New test files are named here;
they do not exist yet. Jobs are in dependency order.

1. **VIP intents.** Add `build_nat_intents(fg_config)` returning `static_vip`
   and `port_forward` intents (no policy data yet).
   Files: `FortiGateToFTDTool/nat_intent.py` (new), `tests/test_nat_intent.py` (new).
   Finish line: a config with one static VIP and one TCP port forward yields two
   intents with the fields of section 3.1; a non-mapping input yields `([], empty report)`.

2. **VIP usage from policies.** Fill `real_intfs`, `ext_intfs_from_policies`,
   `used_by_policies`, expanding `firewall_vipgrp`; detect `ext_is_interface_ip`
   from `system_interface`.
   Files: `FortiGateToFTDTool/nat_intent.py`, `tests/test_nat_intent.py`.
   Finish line: a VIP used by two policies with different `dstintf` lists both;
   a VIP reached only through a vipgrp is still marked used; `extip 0.0.0.0`
   sets `ext_is_interface_ip`.

3. **Source NAT intents.** Emit `interface_pat` and `pool_snat` from policies;
   merge identical ones; honour `status`, `action` and central NAT.
   Central NAT is detected from `firewall_central-snat-map` entries (section 1).
   Before relying on `system_settings` at all, check the key and its shape
   against a real parsed FortiGate configuration; if none is at hand, keep it as
   the optional extra signal section 1 describes, or leave it out. Its absence
   or an unknown shape must never raise and never count as "central NAT off"
   by itself.
   Files: `FortiGateToFTDTool/nat_intent.py`, `tests/test_nat_intent.py`.
   Finish line: three policies (plain NAT, pool NAT, disabled NAT) yield two
   intents; adding a `firewall_central-snat-map` entry yields none; the same
   three policies with no `system_settings` key, with `system_settings` as a
   string, and with `central-nat: disable` still yield two.

4. **Report lists.** Produce `unmapped` / `approximated` / `needs_review` for
   every "both" row of section 7; expand small port ranges.
   Files: `FortiGateToFTDTool/nat_intent.py`, `tests/test_nat_intent.py`.
   Finish line: one parametrised test per "both" row asserts the list and that
   `reason` is non-empty; an 8443-8445 → 443-445 forward yields three intents.

5. **FTD generated objects.** `NatConverter.__init__` (name maps + existing
   names) and the object generation of section 4.2 with `dedupe_name`.
   Files: `FortiGateToFTDTool/nat_converter.py` (new), `tests/test_nat_converter.py` (new).
   Finish line: a pool named like an existing address object comes out as
   `<name>_2`; object dicts have the keys `AddressConverter.convert` and
   `ServiceConverter.convert` emit.

6. **FTD object NAT payloads.** `static_vip` and `port_forward` → `objectnatrule`
   dicts, plus `get_vip_address_mapping` and `get_vipgrp_members`.
   Files: `FortiGateToFTDTool/nat_converter.py`, `tests/test_nat_converter.py`.
   Finish line: payloads equal the section 5.3 examples for the same input;
   `ext_is_interface_ip` sets `interfaceInTranslatedNetwork` and drops
   `translatedNetwork`; an ambiguous real interface omits `sourceInterface` and
   adds an `approximated` entry.

7. **FTD manual NAT payloads.** `interface_pat` and `pool_snat` → `manualnatrule`
   dicts, one per interface pair and source reference; FTD-only report rows.
   Files: `FortiGateToFTDTool/nat_converter.py`, `tests/test_nat_converter.py`.
   Finish line: a policy with two sources and two `dstintf` yields four rules
   with unique names; the three pool table rows of section 5.3 produce the
   listed fields; a bridge-group interface yields `unmapped`.

8. **FTD converter wiring.** Run `NatConverter` before `PolicyConverter` in
   `main`, merge mappings and generated objects, write the three new files and
   the summary block.
   Files: `FortiGateToFTDTool/fortigate_converter.py`, `tests/test_fortigate_converter_main.py`.
   Finish line: converting a config with a VIP policy writes
   `{base}_object_nat_rules.json`, `{base}_manual_nat_rules.json`,
   `{base}_nat_report.json`; the access rule for that policy exists and its
   destination is `<vip>_real`; a config without NAT writes `[]` files.

9. **NOT CONVERTED block.** Add the `converted` argument to
   `find_unsupported_sections` and pass it from `collect_not_converted` in the
   FTD converter.
   Files: `FortiGateToFTDTool/unsupported_report.py`, `FortiGateToFTDTool/fortigate_converter.py`, `tests/test_unsupported_report.py`, `tests/test_fortigate_converter_main.py`.
   Finish line: with `converted={"firewall vip"}` that section is absent and
   `firewall central-snat-map` still present; with no argument the result is
   unchanged (existing tests pass untouched).

10. **Packaging and docs for the FTD converter.** List the new modules where
    `unsupported_report.py` is listed, and document the new files.
    Files: `build_profiles.json`, `FortiGateToFTDTool/fortigate_converter.py` (header and module list), `README_FortiGate_to_FTD.md`.
    Finish line: a test asserts every profile in `build_profiles.json` that
    lists the module `unsupported_report` also lists `nat_intent` and
    `nat_converter` (add to `tests/test_nat_converter.py`).

11. **FTD importer: containers and references.** `get_nat_container_ids`,
    `resolve_nat_references`, new stat counters.
    Files: `FortiGateToFTDTool/ftd_api_importer.py`, `tests/test_ftd_nat_import.py` (new).
    Finish line: with a mocked session, references come back with `id` and
    `version`; an unknown object returns `(False, message)` naming it.

12. **FTD importer: create and import phases.** `create_object_nat_rule`,
    `create_manual_nat_rule`, `import_object_nat_rules`,
    `import_manual_nat_rules`; choose the after-auto container; record in a code
    comment what the device's API Explorer shows for container names and
    `patOptions`.
    Files: `FortiGateToFTDTool/ftd_api_importer.py`, `tests/test_ftd_nat_import.py`.
    Finish line: mocked POSTs go to `/policy/objectnatpolicies/<id>/objectnatrules`
    and `/policy/manualnatpolicies/<id>/manualnatrules`; a 422 duplicate is
    counted as updated or skipped, not failed; a second run posts nothing new.

13. **FTD importer: order, flag, old folders.** Insert the phases after static
    routes; add `--only-nat-rules` and the `--type` choice; skip absent files in
    a full import; add the endpoints to `_FDM_ENDPOINTS`.
    Files: `FortiGateToFTDTool/ftd_api_importer.py`, `FortiGateToFTDTool/ftd_api_base.py`, `tests/test_ftd_nat_import.py`.
    Finish line: recorded phase labels show NAT between "Static Routes" and
    "Access Rules"; a full import of a folder without NAT files returns the same
    exit code as before; `--only-nat-rules` on a missing file fails.

14. **FTD cleanup.** `--delete-nat-rules`, part of `--delete-all`, after access
    rules and before zones and objects.
    Files: `FortiGateToFTDTool/ftd_api_cleanup.py`, `tests/test_ftd_nat_cleanup.py` (new), `README_FortiGate_to_FTD.md`.
    Finish line: with a mocked client, `--delete-all --dry-run` lists the NAT
    phase after "Access Rules" and before "Security Zones".

15. **GUI: FTD import step.** Add the NAT entry to the FTD selective-import list.
    Files: `gui_app.py`, `tests/test_gui_selective_import.py`.
    Finish line: the FTD step list contains `--only-nat-rules` immediately
    before `--only-rules`; the PAN-OS list is unchanged.

16. **PAN-OS reference and XPath.** Add `"nat_rule"` to `XPATHS`; add a "NAT
    Rules" payload section to the reference with the XML of section 6.1.
    Files: `FortiGateToPaloAltoTool/panos_api_base.py`, `FortiGateToPaloAltoTool/PANOS_API_REFERENCE.md`, `tests/test_pa_nat_converter.py` (new).
    Finish line: `XPATHS["nat_rule"]` ends with `/rulebase/nat/rules`.

17. **PAN-OS generated objects and VIP rules.** `PANatConverter` with object
    generation (`dedup_name`), static and port-forward rules,
    `get_vip_address_mapping`, `get_vipgrp_members`, `get_vip_service_overrides`.
    Files: `FortiGateToPaloAltoTool/pa_nat_converter.py` (new), `tests/test_pa_nat_converter.py`.
    Finish line: one known real zone gives a `static-ip` rule with
    `bi_directional`; none gives a destination-translation rule plus an
    `approximated` entry; a port forward carries `translated_port` and a
    generated service.

18. **PAN-OS source NAT rules.** `interface_pat` and `pool_snat` → rule dicts;
    PAN-OS-only report rows.
    Files: `FortiGateToPaloAltoTool/pa_nat_converter.py`, `tests/test_pa_nat_converter.py`.
    Finish line: a NAT policy yields `dynamic-ip-and-port` with the mapped
    interface; a `one-to-one` pool yields `dynamic-ip`; VIP rules precede source
    NAT rules in the output list.

19. **PAN-OS converter wiring.** Run `PANatConverter` before `PAPolicyConverter`,
    merge mappings and objects, pass `get_vipgrp_members()` as the new
    `vip_group_members` argument of `PAPolicyConverter.set_split_services` and
    expand it in `_resolve_addresses` (section 3.2), apply service overrides, write
    `{base}_nat_rules.json` and `{base}_nat_report.json`, pass `converted` to
    `find_unsupported_sections`.
    Files: `FortiGateToPaloAltoTool/pa_converter.py`, `FortiGateToPaloAltoTool/pa_policy_converter.py`, `tests/test_pa_converter_not_converted.py`, `tests/test_pa_nat_converter.py`.
    Finish line: converting a VIP config writes both files; the security rule's
    destination is `<vip>_ext`; with `extport != mappedport` its service is the
    generated one; NOT CONVERTED no longer lists `firewall vip`. A policy whose
    `dstaddr` is a vipgrp of two VIPs gets both `<vip>_ext` names as its
    destination, in member order, and not the vipgrp name; a vipgrp listed next
    to one of its own members does not repeat that name; a vipgrp with no
    converted member lands in the filtered references; a member with
    `extport != mappedport` swaps the rule's service as a direct VIP would; and
    `set_split_services` called without `vip_group_members` resolves addresses
    as before.

20. **PAN-OS importer and cleanup.** `_build_nat_rule_xml`, the `import_all`
    step, `"nat_rule"` in `delete_order`.
    Files: `FortiGateToPaloAltoTool/panos_api_importer.py`, `FortiGateToPaloAltoTool/panos_api_cleanup.py`, `tests/test_pa_nat_converter.py`.
    Finish line: the builder's output for the section 6.2 dict parses as XML and
    contains `<interface-address>`; in `delete_order`, `nat_rule` sits between
    `security_rule` and `service_group`; `import_all` on a folder without
    `{base}_nat_rules.json` returns `True`.

21. **Close out.** Tick the two TODO items, update the limitation texts that say
    NAT is not converted for FortiGate sources, add a release note.
    Files: `TODO.md`, `README.md`, `RELEASENOTES.md`, `gui_app.py` (help text only).
    Finish line: `tests/test_gui_help_directions.py` and the full suite pass; no
    FortiGate-source help text still says NAT is dropped.
