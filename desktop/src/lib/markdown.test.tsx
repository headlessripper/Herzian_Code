import { render, screen } from "@testing-library/react";
import { Markdown, fromHtml } from "./markdown";

test("model card Markdown renders as headings, lists, tables, code, quotes and safe links", () => {
  const md = "# Title\n\nSome **bold**, *it* and `code` with a [link](docs/a.md).\n\n- one\n- two\n  - nested\n\n1. first\n2. second\n\n| a | b |\n|---|--:|\n| 1 | 2 |\n\n```python\nprint('hi')\n```\n\n> quoted\n\n---\n\n[bad](javascript:alert(1))";
  const { container } = render(<Markdown text={md} base="https://huggingface.co/o/m/blob/main/" />);
  expect(screen.getByRole("heading", { level: 1, name: "Title" })).toBeInTheDocument();
  expect(container.querySelector("strong")?.textContent).toBe("bold");
  expect(container.querySelector("em")?.textContent).toBe("it");
  expect(screen.getByRole("link", { name: "link" }).getAttribute("href")).toBe("https://huggingface.co/o/m/blob/main/docs/a.md");
  expect(container.querySelectorAll("ul li").length).toBe(3);
  expect(container.querySelector("ul ul li")?.textContent).toBe("nested");
  expect(container.querySelectorAll("ol li").length).toBe(2);
  expect(screen.getByRole("table")).toBeInTheDocument();
  expect(container.querySelector("td:last-child")?.getAttribute("style")).toContain("right");
  expect(container.querySelector("pre code")?.textContent).toBe("print('hi')");
  expect(container.querySelector("blockquote")?.textContent).toBe("quoted");
  expect(container.querySelector("hr")).not.toBeNull();
  expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
});

test("the HTML in model cards becomes Markdown and scripts never survive", () => {
  const out = fromHtml('<p align="center"><img src="logo.png" alt="Logo" width="200"/></p><a href="https://x.io">X</a><script>alert(1)</script><br>');
  expect(out).toContain('![Logo](logo.png "w=200")');
  expect(out).toContain("[X](https://x.io)");
  expect(out).not.toContain("<script>");
  const { container } = render(<Markdown text={'<img src="logo.png" alt="Logo"/>'} imgBase="https://huggingface.co/o/m/resolve/main/" />);
  expect(container.querySelector("img")?.getAttribute("src")).toBe("https://huggingface.co/o/m/resolve/main/logo.png");
  expect(container.innerHTML).not.toContain("script");
});
