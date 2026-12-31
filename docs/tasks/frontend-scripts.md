# Trilium frontend scripts and widgets

**Use when:** writing or changing a Trilium frontend script, widget, launch bar widget, Preact component or page script.

## Always use JSX for dashboards

Write every dashboard and every dashboard component in JSX (Preact), never with jQuery or by building the DOM by hand. That covers render pages, widgets and the parts they share.

If no `notes` command can put the JSX in place, stop and say so. Don't write it another way instead.

## Read first

`dist/llms/llms.txt`, with attention to what it says about JSX and Preact.

**Don't follow a link in it without permission.** To ask, give the link and explain why you think you should follow it, then wait for an answer.

If the file is missing, say so. Don't work from memory of it.
