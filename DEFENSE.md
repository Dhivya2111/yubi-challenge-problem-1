# Technical defense guide

## Walk through one valuation

1. Open `sample_data/portfolio.json` and inspect **SYN-AMORT-STUB**. Its long first stub ends contractually on March 31, which is marked as a synthetic holiday. Following pays the coupon and 1,250 of principal on April 1. A buyer settling on March 31 is entitled to both. The next coupon uses the reduced contractual balance and starts accruing from March 31.
2. Run the Decimal CLI with `--show-cash-flows`. Point to the separately stored accrual boundaries, payment date and discount period for that first payment. The quote is a flat 9.1% nominal annual yield with quarterly compounding.
3. Compare **SYN-BULLET-EOM**. Modified following pays its August contractual coupon early. On settlement on the payment date the buyer receives later flows. The supplied yield drives valuation, the clean quote produces implied YTM, and the two price–quantity observations produce signed arc demand elasticity.
4. Compare the NumPy output and the raw measurements in `benchmarks/results.json`. Explain how the same prepared inputs drive both valuations and why the speedup narrows when contract preparation enters the measurement.

## Questions to expect

| Question | Technical answer |
| --- | --- |
| What guarantees a unique YTM? | Above the undiscounted floor, positive cash flows with at least one positive discount time yield a strictly decreasing, continuous price curve from infinity to the floor on $y>-m$. A 30/360 zero-time flow contributes to the floor. |
| Why choose log discount-base coordinates? | They remove the finite lower yield boundary from the iteration and permit an analytical bracket. At the lower end one term reaches the whole residual quote. At the upper end each term is at most one share of that quote. |
| Where does convexity come from? | The second derivative of a cash flow's discount factor introduces $n_i(n_i+1)/(mb)^2$. Divide the sum weighted by PV by dirty price. The tests check both derivatives independently with central differences. |
| How is DV01 defined? | It uses the signed local derivative and reports the estimated currency gain for a one-basis-point downward move. A finite shock also contains convexity and higher-order effects. |
| How do you handle a long stub? | Both stub boundaries are contractual. Multiply opening principal by the fixed coupon rate and the day-count fraction across the whole stub. An explicit first or penultimate date sets the regular interior grid. |
| Why use Decimal and float64? | Decimal protects the pricing reference and quote inversion from binary input rounding. NumPy accelerates repeated valuations with vectorized discounting and reduction. The benchmark measures their deviation rather than assuming it. |
| Can the same snapshot serve multiple threads? | Bond and cash-flow models are frozen. Packed arrays are read-only and each price call owns its scratch and output arrays. Each Decimal call receives its own copy of the fixed context. |
| What changes at 10× throughput? | Measure scheduling, packing and price time independently. Reuse compiled settlement snapshots where possible. Partition unique snapshots into bounded batches and preserve their original order when merging results. |
| How do you estimate demand elasticity? | Divide the midpoint-normalized quantity change by the midpoint-normalized price change across two supplied observations. The estimate is descriptive. A causal interpretation needs data or an explicit demand model that addresses confounding. |

## Freeze and submit

Complete the following steps before **2:00 PM IST**, the candidate's submission deadline.

1. Open GitHub's new-repository page and create an empty SHA-1 repository. Choose public visibility or give the designated reviewers access to a private repository. Leave the README, license and gitignore initialization options unchecked. [Create a GitHub repository](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository)
2. In `SUBMISSION.md`, replace the three `[TO BE FILLED]` fields with your full name, institution and roll identifier, and the repository's `https://github.com/OWNER/REPO` page URL. Leave `Target Commit Hash: [TO BE VERIFIED]` in the file and provide the verified hash in the coordinator's submission. A commit hash depends on its own file contents.
3. Run the first block in PowerShell. Replace the Git identity values with your name and GitHub email or GitHub-provided no-reply address. Check the staged file list before running the second block. Git Credential Manager can prompt for GitHub sign-in during the push. [Push a local repository to GitHub](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

```powershell
# Run from the repository root.
$git = if (Get-Command git -ErrorAction SilentlyContinue) { 'git' } else { '.\.tools\mingit\cmd\git.exe' }
function Invoke-RepoGit {
    & $git @args
    if ($LASTEXITCODE -ne 0) { throw "Git command failed ($($args[0]))" }
}

$report = Get-Content -Raw -Encoding UTF8 -LiteralPath SUBMISSION.md
if ($report.Contains('[TO BE FILLED]')) { throw 'Fill in candidate and repository details.' }
$wordCount = [regex]::Matches($report, '\S+').Count
$lexicalCount = [regex]::Matches($report, "\b\w+(?:[-\u2019']\w+)*\b").Count
if ([Math]::Max($wordCount, $lexicalCount) -gt 800) { throw 'Shorten SUBMISSION.md to 800 words.' }
$repo = [regex]::Match($report, '(?m)^GitHub Repository Link: (https://github\.com/[\w.-]+/[\w.-]+)\s*$')
if (!$repo.Success) { throw 'Use the HTTPS GitHub repository page URL in SUBMISSION.md.' }
$repoUrl = $repo.Groups[1].Value

Invoke-RepoGit config --local user.name 'YOUR FULL NAME'
Invoke-RepoGit config --local user.email 'YOUR GITHUB EMAIL'
Invoke-RepoGit add -- .gitignore .dockerignore Dockerfile Makefile README.md SUBMISSION.md DEFENSE.md VERIFICATION.md requirements.txt src tests sample_data benchmarks
Invoke-RepoGit diff --cached --check
Invoke-RepoGit diff --cached --name-only
```

```powershell
Invoke-RepoGit commit -m 'Submit Problem 1 bond pricing engine'
Invoke-RepoGit remote add origin $repoUrl
Invoke-RepoGit push -u origin main
$frozen = Invoke-RepoGit rev-parse HEAD
$remoteMain = Invoke-RepoGit ls-remote --exit-code origin refs/heads/main
if (($remoteMain -split '\s+')[0] -ne $frozen) { throw 'Local and GitHub SHAs differ.' }
$frozen
```

Send your full name, institution and roll identifier, **Problem 1 — High-Precision Bond Pricing Engine**, repository URL and the full printed SHA to the assigned campus coordinator before **2:00 PM IST**. Keep the submitted branch frozen after the deadline.
