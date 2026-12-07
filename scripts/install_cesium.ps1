$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$cachePath = Join-Path $projectRoot '.cache/cesium'
$assetPath = Join-Path $projectRoot 'monitoring/web/assets/cesium/1.147.0'
New-Item -ItemType Directory -Force $cachePath, $assetPath | Out-Null
& npm.cmd pack cesium@1.147.0 --pack-destination $cachePath --silent
if ($LASTEXITCODE -ne 0) { throw 'Téléchargement Cesium impossible.' }
$archivePath = Join-Path $cachePath 'cesium-1.147.0.tgz'
& tar -xzf $archivePath -C $assetPath --strip-components=3 package/Build/Cesium
if ($LASTEXITCODE -ne 0) { throw 'Extraction Cesium impossible.' }
& tar -xzf $archivePath -C $assetPath --strip-components=1 package/LICENSE.md
if ($LASTEXITCODE -ne 0) { throw 'Licence Cesium manquante.' }
Write-Output "CesiumJS 1.147.0 installé dans $assetPath. Inclure ce répertoire dans les livraisons."
