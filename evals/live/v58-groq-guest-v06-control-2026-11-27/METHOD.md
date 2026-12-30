# Post-CI closed guest V06 control

- Use the exact tested pull request commit and all eight successful PR Checks jobs.
- Verify the Free tier and available quota in Groq Console. Reserve one POST and USD 0. Use Groq GPT-OSS 20B, low reasoning and at most 1,000 completion tokens. Stop after the first attempt.
- Use a new closed guest instance and PostgreSQL volume. Verify the request matches v55 aside from the guest identifiers. Check that the guest-only release rule is active before the POST. Supply the key on stdin.
- Compare the raw output and resulting card with v55 and the V06 rubric. Preserve all prior records, retain the isolated data and stop the instance. No human review decision is recorded by the runner.
