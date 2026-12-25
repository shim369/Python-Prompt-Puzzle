import type { Metadata } from "next";

import { getDictionary, isLang } from "@/lib/i18n";
import { resolveLang } from "@/lib/server";

type Params = Promise<{ lang: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const { lang } = await params;
  return { title: getDictionary(isLang(lang) ? lang : "en").about.heading };
}

export default async function About({ params }: { params: Params }) {
  const { t } = await resolveLang(params);
  const sections = [
    { heading: t.about.rulesHeading, items: [t.about.rules1, t.about.rules2, t.about.rules3, t.about.rules4] },
    { heading: t.about.limitsHeading, items: [t.about.limits1, t.about.limits2] },
    { heading: t.about.dataHeading, items: [t.about.data1, t.about.data2, t.about.data3] },
  ];
  return (
    <article className="max-w-2xl space-y-8">
      <h1 className="text-3xl font-bold tracking-tight">{t.about.heading}</h1>
      {sections.map((section) => (
        <section key={section.heading} className="space-y-2">
          <h2 className="text-xl font-semibold">{section.heading}</h2>
          <ul className="list-disc space-y-1 pl-5">
            {section.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
    </article>
  );
}
