# coachtrinity.com

The landing page for Trinity. One static page with no build step: everything
that is served lives in `public/`.

```bash
python3 -m http.server 4173 --directory public    # preview at http://127.0.0.1:4173
npx wrangler pages deploy                          # deploy (needs CLOUDFLARE_API_TOKEN)
```

The page is served by the Cloudflare Pages project `coachtrinity`. Current
wrangler needs Node 22.19 or newer; on Node 20 use `npx wrangler@3`.

`og.html` is the source of the share image. To rebuild `public/og.png`, open it
at 1200 x 630 and take a screenshot, for example with headless Chrome:

```bash
chrome --headless=new --window-size=1200,630 --hide-scrollbars \
  --screenshot=public/og.png og.html
```

The terminal output and the numbers on the page are real: they come from the
example plan in `examples/` and the built-in synthetic athlete. When a release
changes them, update the page.

## Analytics

Google Analytics 4 (`G-2S7QGNB9R6`) runs through Google Tag Manager
(`GTM-NH875X4Q`). It is opt-in: the page requests nothing from Google until a
visitor clicks "Allow analytics", and only on `coachtrinity.com`, so local
previews and `*.pages.dev` never send hits. The choice is stored in
`localStorage` as `trinity-consent`; the footer's "Cookie settings" and
`/privacy` let a visitor change it.

The page pushes these events to `dataLayer`. One GTM tag forwards all of them
to GA4 under the same name.

| Event | Fires when | Parameters |
|---|---|---|
| `github_click` (key event) | a link to the repository is clicked | `link_target` (`repo`, `runbook`, `season_report`, `knowledge`, `examples`, `release_notes`, `disclaimer`, `license`), `link_location` (`nav`, `hero`, a section id, `final`, `footer`) |
| `demo_click` | "Run the offline demo" is clicked | `link_location` |
| `command_copy` | the Copy button on the install commands is clicked | `command_id` |
| `faq_open` | an FAQ question is opened | `faq_question` |
| `plan_toggle` | the example season is switched by hand | `plan_state` (`pass`, `fail`) |

GA4 also collects its own `page_view`, `scroll` and outbound `click` events.
To add an event, call `track()` in `index.html`, add its name to the trigger
"CE - site interactions" in GTM, and register any new parameter as a custom
dimension in GA4. If the cookies or the data collected change, update
`public/privacy.html`.
