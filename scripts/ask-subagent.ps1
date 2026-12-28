[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Prompt,

    [Parameter(Mandatory = $true)]
    [string]$Model,

    [Parameter(Mandatory = $true)]
    [string]$Endpoint,

    [Parameter()]
    [string[]]$Files,

    [Parameter()]
    [string]$SearxngUrl = $(if ($env:SEARXNG_URL) { $env:SEARXNG_URL } else { "http://192.168." + "0.60:8080" }),

    [Parameter()]
    [string]$SystemPrompt = "You are an autonomous software engineering and research specialist with workspace and web tools (list_files, search_text, read_file, edit_file, write_file, run_command, web_search, fetch_url). Inspect the repository or search the web as needed before answering. When asked for a second opinion or architecture review, do not modify files. When delegated implementation work, edit the target files directly, verify your changes with run_command or search_text, and summarize what you changed.",

    [Parameter()]
    [int]$MaxSteps = 20
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Get-Location).Path

function Resolve-RepoPath([string]$RelPath) {
    if ([string]::IsNullOrWhiteSpace($RelPath)) {
        throw "Path cannot be empty."
    }
    $full = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $RelPath))
    if (-not $full.StartsWith($RepoRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Access denied outside repository root: $RelPath"
    }
    return $full
}

$tools = @(
    @{
        type = "function"
        function = @{
            name = "list_files"
            description = "List relative file paths in the repository (excludes .git, node_modules, bin, obj)."
            parameters = @{
                type = "object"
                properties = @{
                    subpath = @{ type = "string"; description = "Optional subdirectory relative to repo root" }
                }
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "search_text"
            description = "Search for a regex or text pattern across repository files."
            parameters = @{
                type = "object"
                properties = @{
                    pattern = @{ type = "string"; description = "Text or regex pattern to search for" }
                    glob    = @{ type = "string"; description = "Optional filename filter like *.cs or *.ps1" }
                }
                required = @("pattern")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "read_file"
            description = "Read the UTF-8 contents of a file relative to the repository root."
            parameters = @{
                type = "object"
                properties = @{
                    path = @{ type = "string"; description = "Relative path to the file" }
                }
                required = @("path")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "edit_file"
            description = "Replace an exact unique substring in an existing repository file."
            parameters = @{
                type = "object"
                properties = @{
                    path    = @{ type = "string"; description = "Relative path to the file" }
                    oldText = @{ type = "string"; description = "Exact text block to find (must match uniquely)" }
                    newText = @{ type = "string"; description = "Replacement text block" }
                }
                required = @("path", "oldText", "newText")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "write_file"
            description = "Create a new file or overwrite an entire file relative to the repository root."
            parameters = @{
                type = "object"
                properties = @{
                    path    = @{ type = "string"; description = "Relative path to the file" }
                    content = @{ type = "string"; description = "Full UTF-8 file content to write" }
                }
                required = @("path", "content")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "run_command"
            description = "Run a PowerShell command in the repository root (e.g., tests, git diff, build checks)."
            parameters = @{
                type = "object"
                properties = @{
                    command = @{ type = "string"; description = "PowerShell command to execute" }
                }
                required = @("command")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "web_search"
            description = "Search the web via local SearXNG for documentation, error messages, or technical references."
            parameters = @{
                type = "object"
                properties = @{
                    query = @{ type = "string"; description = "Search query string" }
                    limit = @{ type = "integer"; description = "Max results to return (default 6)" }
                }
                required = @("query")
            }
        }
    },
    @{
        type = "function"
        function = @{
            name = "fetch_url"
            description = "Fetch a web page by URL and extract readable text content."
            parameters = @{
                type = "object"
                properties = @{
                    url      = @{ type = "string"; description = "Full HTTP/HTTPS URL to fetch" }
                    maxChars = @{ type = "integer"; description = "Max characters to return (default 12000)" }
                }
                required = @("url")
            }
        }
    }
)

$fullPrompt = $Prompt
if ($Files -and $Files.Count -gt 0) {
    $fileBlocks = foreach ($file in $Files) {
        if ([string]::IsNullOrWhiteSpace($file)) { continue }
        if (Test-Path -LiteralPath $file) {
            $raw = Get-Content -LiteralPath $file -Raw -Encoding UTF8
            "--- FILE: $file ---`n$raw`n--- END FILE ---"
        }
    }
    if ($fileBlocks) {
        $fullPrompt = ($fileBlocks -join "`n`n") + "`n`n" + $Prompt
    }
}

$messages = [System.Collections.Generic.List[object]]::new()
$messages.Add(@{ role = "system"; content = $SystemPrompt })
$messages.Add(@{ role = "user";   content = $fullPrompt })

for ($step = 1; $step -le $MaxSteps; $step++) {
    $payload = @{
        model       = $Model
        messages    = $messages
        tools       = $tools
        tool_choice = "auto"
    } | ConvertTo-Json -Depth 10

    try {
        $response = Invoke-RestMethod `
            -Uri $Endpoint `
            -Method Post `
            -ContentType "application/json; charset=utf-8" `
            -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) `
            -TimeoutSec 180
    }
    catch {
        Write-Error "Failed to query model '$Model' at $Endpoint : $($_.Exception.Message)"
        exit 1
    }

    $msg = $response.choices[0].message
    $messages.Add($msg)

    if (-not $msg.tool_calls -or $msg.tool_calls.Count -eq 0) {
        Write-Output $msg.content
        exit 0
    }

    foreach ($call in $msg.tool_calls) {
        $fnName = $call.function.name
        $argsObj = if ($call.function.arguments) { $call.function.arguments | ConvertFrom-Json } else { @{} }
        $resultText = ""

        try {
            switch ($fnName) {
                "list_files" {
                    $target = if ($argsObj.subpath) { Resolve-RepoPath $argsObj.subpath } else { $RepoRoot }
                    $items = Get-ChildItem -LiteralPath $target -Recurse -File |
                        Where-Object { $_.FullName -notmatch '\\(\.git|node_modules|bin|obj)\\' } |
                        Select-Object -First 250 |
                        ForEach-Object { [System.IO.Path]::GetRelativePath($RepoRoot, $_.FullName) }
                    $resultText = if ($items) { ($items -join "`n") } else { "No files found." }
                }
                "search_text" {
                    $filter = if ($argsObj.glob) { $argsObj.glob } else { "*" }
                    $matches = Get-ChildItem -LiteralPath $RepoRoot -Recurse -File -Filter $filter |
                        Where-Object { $_.FullName -notmatch '\\(\.git|node_modules|bin|obj)\\' } |
                        Select-String -Pattern $argsObj.pattern |
                        Select-Object -First 60 |
                        ForEach-Object { "$([System.IO.Path]::GetRelativePath($RepoRoot, $_.Path)):$($_.LineNumber): $($_.Line.Trim())" }
                    $resultText = if ($matches) { ($matches -join "`n") } else { "No matches found." }
                }
                "read_file" {
                    $target = Resolve-RepoPath $argsObj.path
                    $resultText = Get-Content -LiteralPath $target -Raw -Encoding UTF8
                }
                "edit_file" {
                    $target = Resolve-RepoPath $argsObj.path
                    $content = Get-Content -LiteralPath $target -Raw -Encoding UTF8
                    $occurrences = ([regex]::Matches($content, [regex]::Escape($argsObj.oldText))).Count
                    if ($occurrences -eq 0) {
                        $resultText = "Error: oldText not found in $($argsObj.path)."
                    }
                    elseif ($occurrences -gt 1) {
                        $resultText = "Error: oldText matched $occurrences times in $($argsObj.path); provide more surrounding lines for a unique match."
                    }
                    else {
                        $updated = $content.Replace($argsObj.oldText, $argsObj.newText)
                        [System.IO.File]::WriteAllText($target, $updated, [System.Text.UTF8Encoding]::new($false))
                        $resultText = "Successfully edited $($argsObj.path)."
                    }
                }
                "write_file" {
                    $target = Resolve-RepoPath $argsObj.path
                    $parentDir = Split-Path -Parent $target
                    if ($parentDir -and -not (Test-Path -LiteralPath $parentDir)) {
                        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
                    }
                    [System.IO.File]::WriteAllText($target, $argsObj.content, [System.Text.UTF8Encoding]::new($false))
                    $resultText = "Successfully wrote $($argsObj.path)."
                }
                "run_command" {
                    $cmdOutput = Invoke-Expression $argsObj.command 2>&1 | Out-String
                    $resultText = if ([string]::IsNullOrWhiteSpace($cmdOutput)) { "(Command completed with no output)" } else { $cmdOutput.Trim() }
                }
                "web_search" {
                    $limit = if ($argsObj.limit) { [int]$argsObj.limit } else { 6 }
                    $baseUrl = $SearxngUrl.TrimEnd('/')
                    $encodedQuery = [System.Uri]::EscapeDataString($argsObj.query)
                    $searchUri = "$baseUrl/search?q=$encodedQuery&format=json"
                    $searchResp = Invoke-RestMethod -Uri $searchUri -Method Get -TimeoutSec 30
                    $hits = $searchResp.results | Select-Object -First $limit | ForEach-Object {
                        "- $($_.title)`n  URL: $($_.url)`n  Snippet: $($_.content)"
                    }
                    $resultText = if ($hits) { ($hits -join "`n`n") } else { "No web search results found." }
                }
                "fetch_url" {
                    $maxChars = if ($argsObj.maxChars) { [int]$argsObj.maxChars } else { 12000 }
                    $rawHtml = (Invoke-WebRequest -Uri $argsObj.url -UseBasicParsing -TimeoutSec 30).Content
                    $noScripts = [regex]::Replace($rawHtml, '(?is)<(script|style)[^>]*>.*?</\1>', ' ')
                    $plain = [System.Net.WebUtility]::HtmlDecode([regex]::Replace($noScripts, '<[^>]+>', ' '))
                    $collapsed = [regex]::Replace($plain, '\s{2,}', "`n").Trim()
                    $resultText = if ($collapsed.Length -gt $maxChars) { $collapsed.Substring(0, $maxChars) + "`n...[truncated]" } else { $collapsed }
                }
                default {
                    $resultText = "Unknown tool: $fnName"
                }
            }
        }
        catch {
            $resultText = "Tool error ($fnName): $($_.Exception.Message)"
        }

        $messages.Add(@{
            role         = "tool"
            tool_call_id = $call.id
            content      = $resultText
        })
    }
}

Write-Warning "Reached MaxSteps ($MaxSteps) without final response."
