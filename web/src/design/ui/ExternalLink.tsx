import type { ReactNode } from "react";

interface ExternalLinkProps {
  href: string;
  children: ReactNode;
}

/** Only a web address becomes a link: the address comes from a source and may be anything. */
const WEB_ADDRESS = /^https?:\/\//i;

/** A link to a page outside the app, opened in a new tab. Anything but http(s) stays text. */
export function ExternalLink({ href, children }: ExternalLinkProps) {
  if (!WEB_ADDRESS.test(href)) return <span>{children}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="break-all text-accent underline-offset-2 hover:underline"
    >
      {children}
    </a>
  );
}
