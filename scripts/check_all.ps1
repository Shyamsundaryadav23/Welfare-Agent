# Run every automated check (Windows PowerShell). NOTE: not exercised in the Linux authoring sandbox.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
Write-Host "== backend tests"
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q; if ($LASTEXITCODE) { throw "backend tests failed" }
Write-Host "== dataset validation"
.\.venv\Scripts\python.exe -m app.cli validate-data; if ($LASTEXITCODE) { throw "dataset validation failed" }
Pop-Location
Write-Host "== frontend typecheck/tests/build"
Push-Location frontend
npm run typecheck; if ($LASTEXITCODE) { throw "typecheck failed" }
npm test;          if ($LASTEXITCODE) { throw "frontend tests failed" }
npm run build;     if ($LASTEXITCODE) { throw "build failed" }
Pop-Location
Write-Host "ALL CHECKS PASSED"
