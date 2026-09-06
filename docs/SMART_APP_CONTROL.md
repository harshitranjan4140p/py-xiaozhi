# Smart App Control blocks local Ren builds

## Confirmed diagnosis

On 2026-09-05, Ren failed at `scripts/start-ren.ps1` because Windows Smart App
Control was in enforcement mode (`VerifiedAndReputablePolicyState = 1`). Windows
Code Integrity events 3033 and 3077 named policy
`{0283AC0F-FFF1-49AE-ADA1-8A933130CAD6}` and rejected:

- `artifacts/app/Ren.Shell.exe`, which is unsigned;
- `artifacts/app/Ren.Shell.dll`, even when loaded through Microsoft's signed
  `dotnet.exe`;
- the project-local Python executable; and
- unsigned native Python modules including `pydantic_core`, `orjson`,
  `curl_cffi`, and River's Rust extension.

This is not a PowerShell execution-policy problem. `-ExecutionPolicy Bypass`,
`Start-Process`, and launching the DLL through `dotnet.exe` do not override Code
Integrity. The launcher now detects this condition and stops with a useful
message instead of exposing a generic `Start-Process` exception.

## Supported remedies

For distribution, sign Ren and every executable/native dependency with an RSA
code-signing certificate from a provider in Microsoft's Trusted Root Program,
or distribute it through the Microsoft Store. A self-signed certificate is not
enough for Smart App Control. Ren currently has no trusted signing identity.

For a personal development PC, Windows offers **Windows Security > App & browser
control > Smart App Control settings > Off**. This affects the whole machine,
not only Ren. Microsoft documents that after Smart App Control is turned Off it
cannot be turned On again without resetting or reinstalling Windows. Ren does
not make that irreversible security change automatically.

Microsoft references:

- [Smart App Control overview](https://learn.microsoft.com/windows/apps/develop/smart-app-control/overview)
- [Signing for Smart App Control](https://learn.microsoft.com/windows/apps/develop/smart-app-control/code-signing-for-smart-app-control)
- [SmartScreen reputation and distribution options](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation)

## After choosing a remedy

Restart Windows if Windows Security requests it. Then run `start.bat` again.
If Smart App Control is Off, the launcher proceeds normally. If using trusted
signing, verify `Get-AuthenticodeSignature artifacts/app/Ren.Shell.exe` reports
`Valid`; native Python modules must also be trusted or Windows can stop Core
after the shell starts.

The earlier unit-test workaround that used Codex's signed Python runtime does
not make a deployable Ren runtime and is intentionally not used by `start.bat`.
