# Security

Report a problem privately with GitHub's "Report a vulnerability" button on the Security tab of this repository, not in
a public issue. Fixes go into the latest version only.

Worth reporting: a way to read the state from another computer or from a website open in the browser, to make a record run
something, or a private value of a form that [docs/settings.md](docs/settings.md#what-is-hidden) says is hidden, but is not.

What it does not do: it cannot know a private value that has no such form and is on no list. The record is an ordinary
file without encryption, and nothing in it is hidden. With `--gauges-ssh` it runs one fixed command on the computer you
name, with your own SSH access.
