// Run with omp --no-extensions -e tests/test_translation_progress.ts --no-session.
// TRANSLATION_PROGRESS_RENDER=legacy|en additionally opens the actual extension overlay.
import assert from "node:assert/strict";
import { mkdtemp, mkdir, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import translationProgress, { projectTranslationProgress } from "../.omp/extensions/translation-progress";

type Manifest = Parameters<typeof projectTranslationProgress>[0];
type Pipeline = NonNullable<Parameters<typeof projectTranslationProgress>[1]>;

function fixtures() {
	const manifest: Manifest = {
		kind: "native-manual", source_sha256: "source", translation_rules_sha256: "rules",
		page_count: 9, target_pages: [1, 2, 3, 4, 5, 6, 7, 8, 9], pages: {},
	};
	for (const page of manifest.target_pages) manifest.pages[page] = {
		conversion_status: "success", extraction_review: "pending",
		translation_status: "pending", translation_review: "pending",
	};
	const phases = ["en_review_ready", "en_prepare_ready", "en_recheck_ready", "en_source_blocked",
		"active", "draft_ready", "active", "active", "active"];
	const pipeline: Pipeline = {
		kind: "native-translation-pipeline", schema_version: 1, source_sha256: "source",
		translation_rules_sha256: "rules", limits: { agent_workers: 4, api_workers: 1 }, pages: {}, jobs: [],
	};
	phases.forEach((phase, i) => { pipeline.pages[i + 1] = { phase }; });
	for (const [page, kind] of [[5, "en_review"], [7, "en_prepare"], [8, "en_recheck"], [9, "draft"]] as const) {
		pipeline.jobs.push({ id: `job-${page}`, kind, state: "claimed", pages: [page], attempts: [{ worker_id: `worker-${page}` }] });
	}
	Object.assign(pipeline.jobs[0].attempts[0], {
		completion_path: "attempt/completion.json", completion_sha256: "completion", worker_completed_at: null,
	});
	Object.assign(pipeline.jobs[1].attempts[0], { worker_completed_at: "2026-12-05T00:00:00Z" });
	Object.assign(pipeline.jobs[2].attempts[0], {
		completion_path: "collected/completion.json", completion_sha256: "completion",
		collection_path: "collected/collection.json", collection_sha256: "collection",
	});
	pipeline.jobs[3].retry_not_before = "2026-12-05T23:59:00Z";
	manifest.pages[4].extraction_review = "blocked";
	Object.assign(manifest.pages[6], {
		extraction_review: "verified", extraction_review_schema: 1,
		extraction_review_path: "admitted/en-report.json", extraction_review_sha256: "canonical",
		extraction_critical_open: 0, extraction_major_open: 0,
	});
	pipeline.jobs.push({ id: "admitted", kind: "en_recheck", state: "succeeded", pages: [6], attempts: [{
		worker_id: "independent", directory: "admitted", admitted_at: "2026-12-05T00:00:00Z", outcome: "verified",
	}] });
	// Historical partial acceptance must neither count as admission nor override the canonical phase.
	pipeline.jobs.push({ id: "partial", kind: "en_review", state: "succeeded", pages: [1], attempts: [{
		worker_id: "old", directory: "partial", outcome: "incomplete",
	}] });
	return { manifest, pipeline };
}

function text(manifest: Manifest, pipeline?: Pipeline) {
	return projectTranslationProgress(manifest, pipeline).map(line => line.map(span => span.t).join("")).join("\n");
}

function checkProjection() {
	const { manifest, pipeline } = fixtures();
	let output = text(manifest, pipeline);
	assert.match(output, /Готовы к назначению: 4  ·  Завершены, ждут сбора: 1/);
	assert.match(output, /Допущены EN \(текущая привязка\): 1  ·  Блокировки источника: 1/);
	assert.match(output, /Страницы диспетчера: 9\/9/);
	assert.match(output, /ожидают сверки EN: 1/);
	assert.match(output, /ожидают исправлений EN: 1/);
	assert.match(output, /ожидают перепроверки EN: 1/);
	assert.match(output, /EN заблокирован источником: 1/);
	assert.match(output, /в работе: 4/);
	assert.match(output, /агенты 3\/4  ·  API 1\/1/);
	assert.match(output, /независимая перепроверка EN/);
	assert.match(output, /Событие собрано · collection.json/);
	assert.match(output, /Provider retry-not-before · job-9: 2026-12-05T23:59:00Z/);
	assert.match(output, /резервирования, не проверка живости/);
	assert.match(output, /1\/9  Визуально сверено EN/);
	assert.match(output, /0\/9  Проверено RU/);

	pipeline.jobs[0].attempts[0].collection_path = "attempt/collection.json";
	assert.match(text(manifest, pipeline), /Завершены, ждут сбора: 0/);
	delete pipeline.jobs[0].attempts[0].collection_path;
	delete pipeline.jobs[0].attempts[0].completion_sha256;
	assert.match(text(manifest, pipeline), /Завершены, ждут сбора: 0/);
	manifest.pages[6].extraction_review_path = "replaced/en-report.json";
	assert.match(text(manifest, pipeline), /Допущены EN \(текущая привязка\): 0/);
	manifest.pages[6].extraction_review_path = "admitted/en-report.json";
	pipeline.jobs[4].attempts[0].outcome = "incomplete";
	assert.match(text(manifest, pipeline), /Допущены EN \(текущая привязка\): 0/);
	delete manifest.pages[6].extraction_major_open;
	assert.match(text(manifest, pipeline), /0\/9  Визуально сверено EN/);

	const legacy = fixtures();
	for (const page of Object.values(legacy.manifest.pages)) Object.assign(page, {
		extraction_review: "verified", translation_status: "verified", translation_review: "verified",
	});
	for (const key of ["extraction_review_schema", "extraction_review_path", "extraction_review_sha256", "extraction_critical_open", "extraction_major_open"] as const) delete legacy.manifest.pages[6][key];
	output = text(legacy.manifest);
	assert.match(output, /9\/9  Визуально сверено EN/);
	assert.match(output, /9\/9  Проверено RU/);
	assert.match(output, /Очередь пакетов не сохранена/);
	legacy.pipeline.pages[1].phase = "review_ready";
	legacy.pipeline.pages[2].phase = "verified";
	assert.match(text(legacy.manifest, legacy.pipeline), /ожидают рецензии: 1/);
	assert.match(text(legacy.manifest, legacy.pipeline), /проверены: 1/);
	assert.throws(() => text(manifest, { ...pipeline, source_sha256: "stale" }), /не совпадают/);
}

export default function testTranslationProgress(pi: ExtensionAPI) {
	let command: Parameters<ExtensionAPI["registerCommand"]>[1] | undefined;
	const capturingAPI = new Proxy(pi, {
		get(target, key, receiver) {
			if (key === "registerCommand") return (_name: string, value: NonNullable<typeof command>) => { command = value; };
			return Reflect.get(target, key, receiver);
		},
	});
	translationProgress(capturingAPI);
	pi.on("session_start", async (_event, ctx) => {
		try {
			checkProjection();
			process.stderr.write("translation-progress: projection assertions passed\n");
			const render = process.env.TRANSLATION_PROGRESS_RENDER;
			if (!render) { process.exit(0); }
			assert.ok(ctx.hasUI, "renderer verification requires the real interactive host");
			const run = await mkdtemp(join(tmpdir(), "translation-progress-"));
			try {
				const { manifest, pipeline } = fixtures();
				if (render === "legacy") {
					for (const page of Object.values(manifest.pages)) {
						page.extraction_review = "pending";
						page.translation_status = "draft";
					}
				} else {
					await mkdir(join(run, "pipeline"));
					await writeFile(join(run, "pipeline/state.json"), JSON.stringify(pipeline));
				}
				await writeFile(join(run, "manifest.json"), JSON.stringify(manifest));
				// Close via real key input from the PTY driver; no replacement UI or renderer.
				await command!.handler(run, ctx);
			} finally { await rm(run, { recursive: true, force: true }); }
			process.stderr.write(`translation-progress: ${render} overlay closed\n`);
			process.exit(0);
		} catch (error) {
			process.stderr.write(`${error instanceof Error ? error.stack : error}\n`);
			process.exit(1);
		}
	});
}
