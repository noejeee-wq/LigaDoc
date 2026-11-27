export type Me = { id: number; name: string; email: string; phone: string | null; role: string; confirmed: boolean; totp: boolean };

export type Meta = {
  me: Me | null;
  privacy_url: string;
  search_url?: string;
  harness_url?: string;
  demo_mode: boolean;
  social_login: Record<string, boolean>;
};

export type DocCard = {
  slug: string;
  title: string;
  summary: string;
  category: string;
  category_name: string;
  price: number;
  popular: boolean;
};

export type Category = { id: string; name: string; count: number };

export type PackageOffer = {
  slug: string;
  label: string;
  summary: string;
  price: number;
  separate: number;
  saving: number;
  parts: { slug: string; title: string; price: number }[];
  question: string;
};

export type FieldDef = {
  key: string;
  label: string;
  type?: "text" | "textarea" | "date" | "person" | "money" | "select" | "check";
  required?: boolean;
  placeholder?: string;
  hint?: string;
  section?: string;
  default?: unknown;
  with?: string[];
  options?: string[];
};

export type Analysis = {
  steps: string[];
  collect: string[];
  deadlines: { label: string; date?: string; span?: string; left?: number | null; note?: string }[];
  where?: string;
  court?: string;
  duty?: { text: string; sum?: number } | null;
  tips: string[];
};

export type DocFull = DocCard & {
  articles: string;
  when_text: string;
  need: string[];
  faq: { q: string; a: string }[];
  fields: FieldDef[];
  is_package: boolean;
};

export type DocPageData = {
  doc: DocFull;
  analysis: Analysis;
  package: PackageOffer | null;
  email: string;
  privacy_url: string;
  keep_days: number;
  related: DocCard[];
};

export type LandingData = {
  packages: PackageOffer[];
  categories: Category[];
  docs_count: number;
  packages_count: number;
  price_min: number;
  price_max: number;
  keep_days: number;
};

export type CatalogData = {
  documents: DocCard[];
  categories: Category[];
  packages: PackageOffer[];
  popular_count: number;
};

export type OrderData = {
  order: {
    id: string; slug: string; title: string; amount: number; status: string; paid: boolean; wiped: boolean; test: boolean;
    preview?: string; hidden?: number; ai_model: string; days: number; can_edit: boolean; is_package: boolean;
  } | null;
  token: string;
  notes: string[];
  notes_locked: number;
  memo: Analysis | null;
};

export type AiFormData = {
  signed_in: boolean;
  status: { enabled: boolean; remaining: number; limit: number; model: string };
  base: { slug: string; title: string } | null;
  titles: string[];
  title: string;
  facts: string;
  max_facts: number;
  keep_days: number;
  is_admin: boolean;
};

export type AiResultData = {
  draft: {
    id: string; title: string; status: string; wiped: boolean; error: string; model: string; seconds: number; revisions: number;
    preview: string; notes: string[]; expires: string; url: string;
  };
  base: { slug: string; title: string; price: number; analysis: Analysis } | null;
  usage: { remaining: number; limit: number };
};

export type PlusPlan = { month: number; year: number | null; year_per_month: number | null };
export type PlusSubscription = { active: boolean; until: number; used: number };
export type PlusInfo = {
  plan: PlusPlan;
  year_discount: number | null;
  ai_daily: number;
  subscription: PlusSubscription | null;
  last_order: { id: string; status: string } | null;
};

export type TextPageData = { html: string };

export type Remark = { level: "error" | "warn" | "tip"; text: string; field?: string; sub?: string; suggest?: string; source?: string };
export type CheckResult = { remarks: Remark[]; ai?: boolean; ai_state?: string };

export type AnswerValue = string | boolean | Record<string, string>;
export type Answers = Record<string, AnswerValue>;

export type HelperDoc = { title: string; url: string; summary?: string; price?: number };
export type HelperMessage = { role: "user" | "assistant"; text: string; documents?: HelperDoc[]; custom?: boolean };
