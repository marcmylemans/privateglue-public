# Contributing to PrivateGlue

Thanks for thinking about helping. The easiest ways to help are a bug report, a feature request, or a thumbs up on an issue you also want.

## Ask a question

Not sure how something works, or want to show how you use PrivateGlue? [Ask in Discussions](https://github.com/marcmylemans/privateglue-public/discussions/categories/q-a). Answers there end up in the user guide.

## Report a bug

[Open a bug report](https://github.com/marcmylemans/privateglue-public/issues/new?template=bug_report.yml). The form asks for your version and how you run PrivateGlue, which is usually all that is needed to reproduce it. Leave out passwords, API keys and real host names: issues are public.

## Suggest a feature

Check the [open feature requests](https://github.com/marcmylemans/privateglue-public/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement) first. If yours is there, give it a thumbs up: that is how we decide what comes next. If not, [open a feature request](https://github.com/marcmylemans/privateglue-public/issues/new?template=feature_request.yml) and describe what you are trying to do.

Issues labelled `parked` are good ideas planned for later. Votes and comments on them still count.

## Improve the documentation

The user guide is at [privateglue.app/docs](https://privateglue.app/docs/). Found something wrong or unclear? Open an issue with the page name and what should change.

## Code

The source of each release is in [`.source/`](.source/). To run it locally with Docker:

```bash
git clone https://github.com/marcmylemans/privateglue-public.git
cd privateglue-public/.source
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Then open `http://localhost:5000`.

`.source/` is replaced on every release, so please open an issue before you start on a larger change. Small, focused pull requests are welcome.

## Security

Please do not report security problems in a public issue. See [SECURITY.md](SECURITY.md).

## Code of conduct

Be kind and assume good intent. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
