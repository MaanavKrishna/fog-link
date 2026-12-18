import type { Metadata } from "next";
import { ClientApp } from "../../src/ClientApp";

export const metadata: Metadata = { title: "What you can do" };

export default function Page() {
  return <ClientApp view="rights" />;
}
