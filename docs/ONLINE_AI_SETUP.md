# AI minutes on the website

The browser version can ask Claude for a draft of the minutes. The API key stays
on the Vercel server in `api/minutes.py`. The page never receives it. Each request
needs an access code, because every draft costs API credits.

## Set up (site owner, once)

1. Create an API key at https://platform.claude.com and add credits. Set a monthly
   spend limit there.
2. Open the project in Vercel, then **Settings > Environment Variables**. Add these
   for **Production** and mark both as sensitive:

   | Name | Value |
   |---|---|
   | `ANTHROPIC_API_KEY` | your key |
   | `MEETMIND_ACCESS_CODE` | a random code of at least 12 characters |

3. Open **Deployments**, choose the latest one, then **Redeploy**. New values work
   only after a new deployment.
4. Open the website. Section 3 now shows **Write minutes with AI**.

Never put the key or the code in GitHub, in chat or in the website files. If a code
leaks, change it in Vercel and redeploy.

## What is sent

The transcript text, its times and the keyword list go to Claude after the user
agrees. The audio is not sent. This function does not store the text. The default
model, `claude-opus-5-6`, requires Anthropic to retain requests for 30 days.

## Limits

- One request accepts 60,000 characters and must finish within 300 seconds.
- There is no per-person limit. Anyone with the code can spend credits, so the
  spend limit in step 1 matters.
- The "Check" notes are simple rules. They can miss mistakes.
