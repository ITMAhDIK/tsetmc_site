# Google AI Studio frontend source

This directory stores the compact source archive used by the GitHub Pages workflow.
The ordered `part-01.b64` ... `part-09.b64` files are chunks of one Base64-encoded
XZ tar archive. The workflow joins them, decodes the archive and extracts the full
React + TypeScript project into `ai_studio_frontend/` before testing/building.

To restore locally:

**Linux / macOS**
```sh
cat part-*.b64 | base64 --decode > ../ai-studio-frontend.tar.xz
tar -xJf ../ai-studio-frontend.tar.xz
```

**Windows PowerShell**
```powershell
$parts = Get-ChildItem part-*.b64 | Sort-Object Name
$encoded = ($parts | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }) -join ''
[IO.File]::WriteAllBytes((Join-Path $PWD 'ai-studio-frontend.tar.xz'), [Convert]::FromBase64String($encoded))
tar -xJf ai-studio-frontend.tar.xz
```

The production Pages site remains on the existing custom domain `tloomberg.ir`.
