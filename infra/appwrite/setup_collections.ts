/**
 * Creates the NaijaCorpus Appwrite database, collections, attributes and indexes.
 *
 * Run: bun run infra/appwrite/setup_collections.ts
 *
 * Requires: APPWRITE_ENDPOINT, APPWRITE_PROJECT_ID, APPWRITE_API_KEY,
 *           APPWRITE_DATABASE_ID (optional, default "naijacorpus")
 *
 * This is the ONLY server-side script that talks to Appwrite directly;
 * the web app isolates the SDK inside web/lib/adapters/appwrite.ts.
 */
import {
  Client,
  Databases,
  DatabasesIndexType,
  OrderBy,
  Permission,
  Role,
} from "node-appwrite";

const DB_ID = process.env.APPWRITE_DATABASE_ID ?? "naijacorpus";

const client = new Client()
  .setEndpoint(process.env.APPWRITE_ENDPOINT ?? "https://cloud.appwrite.io/v1")
  .setProject(process.env.APPWRITE_PROJECT_ID ?? "")
  .setKey(process.env.APPWRITE_API_KEY ?? "");

const db = new Databases(client);

interface AttrSpec {
  key: string;
  type: "string" | "integer" | "boolean" | "datetime" | "enum";
  size?: number;
  required?: boolean;
  default?: string | number | boolean | null;
  elements?: string[];
}

interface IndexSpec {
  key: string;
  type: "key" | "unique" | "fulltext";
  attributes: string[];
  orders?: ("ASC" | "DESC")[];
}

interface CollectionSpec {
  id: string;
  name: string;
  attrs: AttrSpec[];
  indexes: IndexSpec[];
  permissions: string[]; // collection-level permissions (v1: any authenticated user)
}

const authedCreate = [
  Permission.create(Role.users()),
  Permission.read(Role.users()),
  Permission.update(Role.users()),
];
// RAW is append-only: create + read for users, no update/delete granted to users.
const rawPermissions = [Permission.create(Role.users()), Permission.read(Role.users())];
// PROC records are produced by the pipeline with the API key; users get read-only.
const procPermissions = [Permission.read(Role.users())];

const collections: CollectionSpec[] = [
  {
    id: "raw_events",
    name: "Raw Events (RAW — append-only)",
    permissions: rawPermissions,
    attrs: [
      { key: "event_type", type: "string", size: 64, required: true },
      { key: "doc_id", type: "string", size: 128, required: true },
      { key: "sentence_index", type: "integer", required: true },
      { key: "source_language", type: "string", size: 16, required: true },
      { key: "target_language", type: "string", size: 16, required: true },
      { key: "contributor_id", type: "string", size: 128, required: true },
      { key: "chapter", type: "string", size: 128, required: false, default: "" },
      { key: "zone", type: "string", size: 64, required: false, default: "" },
      { key: "primary_language", type: "string", size: 64, required: false, default: "" },
      { key: "payload", type: "string", size: 65000, required: true },
      { key: "created_at", type: "string", size: 64, required: true },
    ],
    indexes: [
      { key: "doc_sentence_idx", type: "key", attributes: ["doc_id", "sentence_index"] },
      { key: "contributor_idx", type: "key", attributes: ["contributor_id"] },
      { key: "event_type_idx", type: "key", attributes: ["event_type"] },
    ],
  },
  {
    id: "profiles",
    name: "Contributor Profiles",
    permissions: authedCreate,
    attrs: [
      { key: "user_id", type: "string", size: 128, required: true },
      { key: "name", type: "string", size: 128, required: true },
      { key: "chapter", type: "string", size: 128, required: true },
      { key: "zone", type: "string", size: 64, required: true },
      { key: "primary_language", type: "string", size: 64, required: true },
      { key: "role", type: "string", size: 16, required: true },
      { key: "points", type: "integer", required: false, default: 0 },
    ],
    indexes: [
      { key: "user_id_unique", type: "unique", attributes: ["user_id"] },
      { key: "points_idx", type: "key", attributes: ["points"], orders: ["DESC"] },
    ],
  },
  {
    id: "seed_snippets",
    name: "Seed Snippets",
    permissions: [Permission.read(Role.users()), Permission.create(Role.users())],
    attrs: [
      { key: "doc_id", type: "string", size: 128, required: true },
      { key: "sentence_index", type: "integer", required: true },
      { key: "source_text", type: "string", size: 65000, required: true },
      { key: "language", type: "string", size: 16, required: true },
    ],
    indexes: [
      { key: "doc_sentence_idx", type: "key", attributes: ["doc_id", "sentence_index"] },
    ],
  },
  {
    id: "proc_records",
    name: "Processed Records (PROC)",
    permissions: procPermissions,
    attrs: [
      { key: "doc_id", type: "string", size: 128, required: true },
      { key: "sentence_index", type: "integer", required: true },
      { key: "record", type: "string", size: 65000, required: true },
      { key: "computed_at", type: "string", size: 64, required: true },
    ],
    indexes: [
      { key: "doc_sentence_idx", type: "key", attributes: ["doc_id", "sentence_index"] },
    ],
  },
];

async function main() {
  console.log(`→ Ensuring database "${DB_ID}"...`);
  try {
    await db.get(DB_ID);
    console.log("  exists");
  } catch {
    await db.create({ databaseId: DB_ID, name: "NaijaCorpus" });
    console.log("  created");
  }

  for (const spec of collections) {
    console.log(`→ Ensuring collection "${spec.id}"...`);
    try {
      await db.getCollection({ databaseId: DB_ID, collectionId: spec.id });
      console.log("  exists");
    } catch {
      await db.createCollection({
        databaseId: DB_ID,
        collectionId: spec.id,
        name: spec.name,
        permissions: spec.permissions,
        documentSecurity: true,
      });
      console.log("  created");
    }

    for (const attr of spec.attrs) {
      try {
        await db.getAttribute({
          databaseId: DB_ID,
          collectionId: spec.id,
          key: attr.key,
        });
        continue;
      } catch {
        /* attribute missing — create below */
      }
      const base = { databaseId: DB_ID, collectionId: spec.id, key: attr.key };
      if (attr.type === "string") {
        await db.createStringAttribute({
          ...base,
          size: attr.size ?? 255,
          required: attr.required ?? false,
          xdefault: (attr.default as string | null | undefined) ?? null,
        });
      } else if (attr.type === "integer") {
        await db.createIntegerAttribute({
          ...base,
          required: attr.required ?? false,
          xdefault: (attr.default as number | null | undefined) ?? null,
        });
      }
      console.log(`  + attribute ${attr.key}`);
    }

    for (const idx of spec.indexes) {
      try {
        await db.getIndex({ databaseId: DB_ID, collectionId: spec.id, key: idx.key });
        continue;
      } catch {
        /* index missing — create below */
      }
      await db.createIndex({
        databaseId: DB_ID,
        collectionId: spec.id,
        key: idx.key,
        type: DatabasesIndexType[idx.type as keyof typeof DatabasesIndexType],
        attributes: idx.attributes,
        orders: idx.orders?.map((o) => (o === "DESC" ? OrderBy.Desc : OrderBy.Asc)),
      });
      console.log(`  + index ${idx.key}`);
    }
    console.log(`✓ ${spec.id} ready`);
  }

  console.log("\nDone. Remember to:");
  console.log('1. Enable the Google OAuth2 provider in the Appwrite console (Auth → Providers).');
  console.log('2. Grant an admin account the auth label "admin" (Auth → Users → Labels).');
  console.log(`3. Keep RAW immutable: never call update/delete on raw_events outside the pipeline export.`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
