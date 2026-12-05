# eero API notes: profile membership

Live observations behind how `eero.set_device_profile` and the per-device
Profile select behave. IDs are placeholders: `<net>` is the network ID,
`<dev>` the device ID (the last segment of the device's `url`), `<profile>`
a profile ID.

## Moving a device into a profile: works

Observed working live, 2026-12-04.

```
PUT /2.2/networks/<net>/profiles/<profile>
{"devices": [{"url": "/2.2/networks/<net>/devices/<other>"}, ..., {"url": "/2.2/networks/<net>/devices/<dev>"}]}
```

The body is the profile's whole current device list plus the device. eero
removes the device from its old profile on its own, because a device has
one profile. The integration sends only this write, then reads
`GET /2.2/networks/<net>/profiles` back to confirm.

## Taking a device out of every profile: no known working request

1. **Rewriting the old profile's list without the device fails.** Seen
   2026-12-04: `PUT /2.2/networks/<net>/profiles/<profile>` with the
   profile's device list minus the device returned HTTP 400 with
   `meta.error` `error.form.errors`. Nothing changed.
2. **A device-level `{"profile": null}` on 2.3 has no effect.** Seen
   2026-12-05: one `PUT /2.3/networks/<net>/devices/<dev>` with body
   `{"profile": null}`.
   - The exact HTTP status and body are unknown. The client used (the
     eerox CLI's `raw` command) reported only `eero api 0:`. It treats a
     reply without the usual `{"meta": ..., "data": ...}` envelope as an
     error, and 2.3 replies apparently do not use it. A plain
     `GET /2.3/networks/<net>/devices/<dev>` failed the same way.
   - It was read back three times, 2 s apart, with
     `GET /2.2/networks/<net>/devices/<dev>` (its `profile` field) and
     `GET /2.2/networks/<net>/profiles`.
   - The device stayed in its profile: eero either ignored the write or
     rejected it.

So the integration refuses `none`, `unassigned`, empty and `null` for
`eero.set_device_profile` with a reason, and the Profile select has no
"no profile" option. To change a device's profile, move it into another
profile.

The eero app may use a request not yet seen. A future attempt should
capture the raw HTTP status and body. Do not use `eerox raw` for 2.3 paths:
it cannot parse 2.3 replies.
