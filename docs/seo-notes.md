# Search visibility notes

Maintainer notes for the GitHub settings and the Pages site (`docs/`,
published from `main /docs`). Excluded from the Pages build in
`_config.yml`, as are the developer documents beside it.

## Going public

The repository is private until the owner decides. Then:

1. Make it public; Settings › Pages: deploy from branch `main`, folder
   `/docs`.
2. Search Console: add the property
   `https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/`
   and verify it with the HTML file method; `googlef4b3a21d0a442387.html`
   is already here (the same file as the other sites). Then submit
   `sitemap.xml`.
3. Remove the *Not released yet* note from `index.md` once the plugin is
   released, and add the Install steps (omv-extras, as on the spindown
   site).

## Repository description (About box)

> OpenMediaVault plugin that keeps a bootable standby copy of the system disk on a second disk, refreshed nightly and before every update.

Website field: `https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/`.

## Topics

`openmediavault`, `omv`, `openmediavault-plugin`, `backup`,
`system-disk`, `boot-disk`, `failover`, `disk-clone`, `rsync`, `uefi`,
`grub`, `nas`, `homelab`, `self-hosted`, `debian`

## Social preview

`images/banner.png` (1600×840): the site's preview image (jekyll-seo-tag
og:image) and GitHub's social preview. Upload it under Settings ›
General › Social preview.

## Search phrases targeted

- OpenMediaVault system disk failure / OMV boot disk died
- OMV clone system disk / openmediavault backup boot drive
- OMV update broke / roll back OpenMediaVault update
- OpenMediaVault USB stick boot redundancy

## On-page setup

- Every page shares `images/banner.png` as its link preview image.
- The home page adds SoftwareApplication structured data
  (`_includes/software-jsonld.html`): free, GPL-3.0, OpenMediaVault 8.
- No visitor counter. Search Console shows search clicks and impressions.
- The plugin sites link to each other where it helps a reader.
