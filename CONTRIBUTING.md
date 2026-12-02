# Contributing to APEX

Bug reports, documentation fixes, and focused pull requests are welcome. Keep proposals centered on improving APEX for its users.

## Report a bug or suggest a change

Check the repository's **Issues** tab for an existing report. For a new bug, include the APEX version or commit, your Windows version, and the affected screen. List the steps to reproduce it and what you expected to happen. Add the FH6 version or storefront if the issue involves a live game connection. For a feature idea, describe the task you are trying to accomplish and where you get stuck.

Share a short, redacted log excerpt or a cropped screenshot if it helps reproduce the issue. Remove account names, gamertags, email addresses, access tokens, and local paths that identify your PC. Copy only the relevant lines from a diagnostic report. Full diagnostic ZIPs can contain game screenshots, OCR readings, and local paths. Use synthetic test data or original artwork for examples where possible.

## Send a pull request

1. Fork the repository on GitHub, clone your fork, and create a branch for the change. Follow the [source setup](README.md#run-from-source) to run APEX locally.
2. Keep the change small enough to review on its own. For larger changes, an issue is a good place to agree on the expected behavior before writing code.
3. Run the relevant checks below. For a UI change, include a screenshot of the affected view using demo or synthetic data.
4. Push the branch to your fork and open a pull request against APEX's `main`. Describe the change, link any related issue, and list what you verified.

Changes to original APEX code are contributed under the [MIT License](LICENSE).
Keep the existing third-party notices. Include code, artwork, and data you have permission to contribute.

Git records the author email in each commit. Use your GitHub-provided no-reply address if you want to keep your email private. [GitHub commit email settings](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)

## Run the checks

From the checkout root in PowerShell, run the launcher, local server, and packaging tests. With Node.js installed, run the offline-page and Studio geometry checks in the same folder.

```powershell
py -3 -B -m unittest tests.test_apex_launcher tests.test_apex_ports tests.test_apex_package
node tests/test_pwa.cjs
node tests/test_studio_model.cjs
```

These checks use local or synthetic data and can run with FH6 closed. To run the
full Python suite, first create the build environment in the
[Windows packaging guide](docs/apex-windows.md#rebuild), then run:

```powershell
.\runtime\apex-build-env\Scripts\python.exe -m pip install pytest==9.1.1
.\runtime\apex-build-env\Scripts\python.exe -B -m pytest -q
```

After a packaging change, rebuild and smoke-test the portable ZIP using the
commands in the Windows packaging guide.
