# AI minutes on the website

The browser version can ask Claude for a draft of the minutes. The API key stays
on the Vercel server in `api/minutes.py`. The page never receives it. No
access code is needed, so **every visitor can spend your API credits**.

## Set up (site owner, once)

1. Create an API key at https://platform.claude.com and add credits. Set a low
   monthly spend limit there. This is the only hard limit on cost.
2. Open the project in Vercel, then **Settings > Environment Variables**. Add this
   for **Production** and mark it as sensitive:

   | Name | Value |
   |---|---|
   | `ANTHROPIC_API_KEY` | your key |

3. Open **Deployments**, choose the latest one, then **Redeploy**. A new value works
   only after a new deployment.
4. Open the website. Section 3 now shows **Write minutes with AI**.

Never put the key in GitHub, in chat or in the website files. To switch AI minutes
off, delete the variable and redeploy.

## What is sent

The transcript text, its times and the keyword list go to Claude after the user
agrees. The audio is not sent. This function does not store the text. The default
model, `claude-opus-5-6`, requires Anthropic to retain requests for 30 days.

## Limits

- One request accepts 40,000 characters and must finish within 300 seconds.
- About 5 drafts per visitor and 30 in total per hour. Each server instance counts
  for itself, so this slows down misuse but does not guarantee a maximum.
- The "Check" notes are simple rules. They can miss mistakes.
