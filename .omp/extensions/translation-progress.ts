import { access, readFile, readdir, stat } from "node:fs/promises";
import { basename, join, resolve } from "node:path";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";
import { onCleanup, signal } from "@oh-my-pi/pi-tui";
import { jsx } from "@oh-my-pi/pi-tui/jsx-runtime";

const INTERVAL_MS = 2_000;
const MAX_BATCHES = 6;
const STAGES: Record<string, string> = {
	pending_en: "в очереди на сверку EN",
	pending_en_proof: "визуальная сверка EN",
	en_incomplete: "сверка EN не завершена",
	en_corrections_pending: "нужны исправления EN",
	pending_en_bind: "подтверждение сверки EN",
	partial_en: "частично проверен EN",
	partial_ru: "частично готов RU",
	pending_ru: "черновик Yandex",
	yandex_failed: "ошибка Yandex",
	postedit: "локальная вычитка RU",
	pending_ru_review: "рецензия RU",
	pending_ru_review_with_source_blocker: "рецензия RU с вопросом к источнику",
	pending_ru_rereview: "повторная рецензия RU",
	pending_ru_bind: "привязка рецензии RU",
};
const JOB_KINDS: Record<string, string> = {
	draft: "черновик Yandex",
	postedit: "вычитка RU",
	review: "рецензия RU",
	repair: "исправления RU",
	en_review: "сверка EN",
	en_prepare: "исправления EN",
	en_recheck: "независимая перепроверка EN",
};
const PHASES: Record<string, string> = {
	en_review_ready: "ожидают сверки EN",
	en_prepare_ready: "ожидают исправлений EN",
	en_recheck_ready: "ожидают перепроверки EN",
	en_source_blocked: "EN заблокирован источником",
	waiting_en: "ожидают EN",
	draft_ready: "ожидают Yandex",
	postedit_ready: "ожидают вычитки",
	review_ready: "ожидают рецензии",
	repair_ready: "ожидают исправлений",
	active: "в работе",
	verified: "проверены",
	source_blocked: "блокировки источника",
	needs_attention: "требуют внимания",
};

type Page = {
	conversion_status: string;
	extraction_review: string;
	translation_status: string;
	translation_review: string;
	source_blocked_pointers?: Record<string, string>;
	extraction_review_schema?: number;
	extraction_review_path?: string;
	extraction_review_sha256?: string;
	extraction_critical_open?: number;
	extraction_major_open?: number;
};
type Manifest = {
	kind: string;
	source_sha256: string;
	translation_rules_sha256?: string;
	page_count: number;
	target_pages: number[];
	pages: Record<string, Page>;
	updated_at?: string;
};
type Batch = {
	physical_pages?: number[];
	pages?: string;
	status?: string;
	subsets?: Batch[];
};
type Queue = { kind: string; batches: Batch[] };
type PipelineJob = {
	id: string;
	kind: string;
	state: string;
	pages: number[];
	retry_not_before?: string | null;
	attempts: {
		worker_id: string | null;
		directory?: string;
		completion_path?: string;
		completion_sha256?: string;
		collection_path?: string;
		collection_sha256?: string;
		worker_completed_at?: string | null;
		admitted_at?: string | null;
		outcome?: string | null;
		retry_not_before?: string | null;
	}[];
};
type Pipeline = {
	kind: string;
	schema_version: number;
	source_sha256: string;
	translation_rules_sha256: string;
	limits: { agent_workers: number; api_workers: number };
	pages: Record<string, { phase: string }>;
	jobs: PipelineJob[];
};
type Span = { t: string; s?: string };
type Line = Span[];

function safe(text: string): string {
	return text.replace(/[\p{Cc}\p{Cf}]/gu, " ");
}

// Writers use atomic replacement. The inode also catches rewrites in the same clock tick.
function jsonFile<T>(path: string, optional = false) {
	let stamp = "";
	let value: T | undefined;
	return async () => {
		const file = await stat(path).catch((error: NodeJS.ErrnoException) => {
			if (optional && error.code === "ENOENT") return undefined;
			throw error;
		});
		if (!file) {
			stamp = "";
			value = undefined;
			return undefined;
		}
		const current = `${file.ino}:${file.mtimeMs}:${file.size}`;
		if (current !== stamp) {
			value = JSON.parse(await readFile(path, "utf8")) as T;
			stamp = current;
		}
		return value;
	};
}

function rangeLabel(pages: number[]): string {
	const groups: string[] = [];
	for (let start = 0, end = 0; start < pages.length; start = end + 1) {
		end = start;
		while (pages[end + 1] === pages[end] + 1) end++;
		groups.push(pages[start] === pages[end] ? `${pages[start]}` : `${pages[start]}–${pages[end]}`);
	}
	return groups.length > 8 ? `${groups.slice(0, 8).join(", ")}, …` : groups.join(", ");
}

function bar(label: string, count: number, total: number): Line {
	const size = 16;
	const fill = Math.floor((count * size) / total);
	return [
		{ t: "━".repeat(fill), s: "accent" },
		{ t: "─".repeat(size - fill), s: "dim" },
		{ t: `  ${count}/${total}  ${label}` },
	];
}

const EN_KINDS: Record<string, true> = { en_review: true, en_prepare: true, en_recheck: true };
const EN_BINDINGS = [
	"extraction_review_schema", "extraction_review_path", "extraction_review_sha256",
	"extraction_critical_open", "extraction_major_open",
] as const;

function enVerified(page: Page): boolean {
	if (page.extraction_review !== "verified") return false;
	if (EN_BINDINGS.every(key => page[key] === undefined)) return true;
	return page.extraction_review_schema === 1 && !!page.extraction_review_path &&
		!!page.extraction_review_sha256 && page.extraction_critical_open === 0 &&
		page.extraction_major_open === 0;
}

function progress(manifest: Manifest): Line[] {
	if (manifest?.kind !== "native-manual" || !Number.isSafeInteger(manifest.page_count) ||
		!Array.isArray(manifest.target_pages) || !manifest.target_pages.length || !manifest.pages) {
		throw new Error("Неполный манифест RUN");
	}
	let extracted = 0, en = 0, reviewed = 0, drafts = 0, pending = 0;
	const blocked: number[] = [];
	const seen = new Set<number>();
	for (const n of manifest.target_pages) {
		const p = manifest.pages[n];
		if (!p || !Number.isSafeInteger(n) || n < 1 || n > manifest.page_count || seen.has(n)) {
			throw new Error("Некорректный список страниц в манифесте");
		}
		seen.add(n);
		if (p.conversion_status === "success") extracted++;
		if (enVerified(p)) en++;
		if (p.extraction_review === "blocked" || p.translation_status === "blocked" ||
			p.translation_review === "blocked" || Object.keys(p.source_blocked_pointers ?? {}).length) {
			blocked.push(n);
		} else if (p.translation_status === "verified" && p.translation_review === "verified") {
			reviewed++;
		} else if (p.translation_status === "draft") {
			drafts++;
		} else {
			pending++;
		}
	}
	const total = manifest.target_pages.length;
	const updated = manifest.updated_at && new Date(manifest.updated_at);
	return [
		bar("Извлечено из PDF", extracted, total),
		bar("Визуально сверено EN", en, total),
		bar("Проверено RU", reviewed, total),
		[{ t: `Черновики: ${drafts}  ·  В очереди: ${pending}  ·  Блокировки: ${blocked.length}` }],
		...(blocked.length ? [[{ t: `Блокировки и открытые замечания: с. ${rangeLabel(blocked.sort((a, b) => a - b))}`, s: "warning" }]] : []),
		...(updated && !Number.isNaN(+updated) ? [[{ t: `Манифест: ${updated.toLocaleString("ru-RU")}`, s: "dim" }]] : []),
	];
}

function queueLines(queue: Queue | undefined, manifest: Manifest): Line[] {
	if (!queue) return [[{ t: "Очередь пакетов не сохранена", s: "dim" }]];
	if (queue.kind !== "native-work-queue" || !Array.isArray(queue.batches)) {
		throw new Error("Не удалось прочитать очередь пакетов");
	}
	const active: Line[] = [];
	let extra = 0;
	for (const group of queue.batches) {
		for (const batch of group.subsets?.length ? group.subsets : [group]) {
			const status = batch.status;
			if (!status || status === "verified" || status === "pending_en") continue;
			const pages = batch.physical_pages;
			if (pages?.length && pages.every(n => manifest.pages[n]?.translation_status === "verified")) continue;
			const label = pages?.length ? rangeLabel(pages) : batch.pages;
			if (!label) continue;
			if (active.length === MAX_BATCHES) extra++;
			else active.push([{ t: `  ${safe(label)}: ${safe(STAGES[status] ?? status)}` }]);
		}
	}
	return active.length ? [
		[{ t: "Этапы ручной очереди · work-queue.json", s: "strong" }], ...active,
		...(extra ? [[{ t: `  Ещё пакетов: ${extra}`, s: "dim" }]] : []),
	] : [[{ t: "В очереди нет отмеченных незавершённых этапов", s: "dim" }]];
}

function pipelineLines(pipeline: Pipeline, manifest: Manifest): Line[] {
	if (!pipeline || pipeline.kind !== "native-translation-pipeline" || pipeline.schema_version !== 1 ||
		typeof pipeline.source_sha256 !== "string" || typeof pipeline.translation_rules_sha256 !== "string" ||
		!pipeline.pages || typeof pipeline.pages !== "object" || Array.isArray(pipeline.pages) ||
		!Array.isArray(pipeline.jobs) || !pipeline.limits ||
		![pipeline.limits.agent_workers, pipeline.limits.api_workers].every(n => Number.isSafeInteger(n) && n > 0)) {
		throw new Error("Не удалось прочитать pipeline/state.json");
	}
	if (pipeline.source_sha256 !== manifest.source_sha256 ||
		pipeline.translation_rules_sha256 !== manifest.translation_rules_sha256) {
		throw new Error("Источник или правила pipeline/state.json не совпадают с манифестом");
	}
	const active = pipeline.jobs.filter(job => job.state === "claimed" || job.state === "committing");
	let agents = 0, api = 0, registered = 0;
	const counts = new Map<string, number>();
	for (const job of active) {
		if (job.kind === "draft") api++;
		else agents++;
	}
	for (const page of manifest.target_pages) {
		const record = pipeline.pages[page];
		if (!record) continue;
		registered++;
		counts.set(record.phase, (counts.get(record.phase) ?? 0) + 1);
	}
	const lines: Line[] = [
		[{ t: "Диспетчер · pipeline/state.json", s: "strong" }],
		[{ t: `Занятые слоты: агенты ${agents}/${pipeline.limits.agent_workers}  ·  API ${api}/${pipeline.limits.api_workers}` }],
	];
	let ready = 0, sourceBlocked = 0;
	for (const [phase, count] of counts) {
		if (phase.endsWith("_ready")) ready += count;
		if (phase === "en_source_blocked" || phase === "source_blocked") sourceBlocked += count;
	}
	const awaitingPages = new Set<number>();
	const admittedPages = new Set<number>();
	for (const job of pipeline.jobs) {
		const attempt = job.attempts.at(-1);
		if (!attempt) continue;
		if ((job.state === "claimed" || job.state === "committing") &&
			attempt.completion_path && attempt.completion_sha256 && !attempt.collection_path) {
			for (const page of job.pages) if (manifest.target_pages.includes(page)) awaitingPages.add(page);
		}
		if (EN_KINDS[job.kind] && job.state === "succeeded" &&
			attempt.admitted_at && attempt.outcome === "verified") {
			for (const page of job.pages) {
				const entry = manifest.pages[page];
				if (entry && enVerified(entry) && attempt.directory &&
					entry.extraction_review_path === `${attempt.directory}/en-report.json`) admittedPages.add(page);
			}
		}
	}
	const awaiting = awaitingPages.size;
	const admitted = admittedPages.size;
	lines.push(
		[{ t: `Готовы к назначению: ${ready}  ·  Завершены, ждут сбора: ${awaiting}` }],
		[{ t: `Допущены EN (текущая привязка): ${admitted}  ·  Блокировки источника: ${sourceBlocked}` }],
	);
	for (const job of active) {
		const worker = job.attempts.at(-1)?.worker_id ?? "исполнитель ещё не привязан";
		const stage = JOB_KINDS[job.kind] ?? job.kind;
		lines.push([{ t: `  ${safe(job.id)} · ${safe(stage)}${job.state === "committing" ? " (приёмка)" : ""} · с. ${rangeLabel(job.pages)} · ${safe(worker)}` }]);
		const attempt = job.attempts.at(-1);
		if (attempt?.completion_path && attempt.completion_sha256 && !attempt.collection_path) {
			lines.push([{ t: "    Завершение доставлено · ожидает сбора", s: "warning" }]);
		} else if (attempt?.collection_path) {
			lines.push([{ t: "    Событие собрано · collection.json", s: "dim" }]);
		}
	}
	if (!active.length) lines.push([{ t: "Нет зарезервированных заданий", s: "dim" }]);
	lines.push([{ t: `Страницы диспетчера: ${registered}/${manifest.target_pages.length}`, s: "strong" }]);
	let phases: string[] = [];
	for (const [phase, count] of counts) {
		phases.push(`${safe(PHASES[phase] ?? phase)}: ${count}`);
		if (phases.length === 3) {
			lines.push([{ t: phases.join("  ·  ") }]);
			phases = [];
		}
	}
	if (phases.length) lines.push([{ t: phases.join("  ·  ") }]);
	lines.push([{ t: "Занятые слоты — резервирования, не проверка живости исполнителей", s: "dim" }]);
	for (const job of pipeline.jobs) {
		const deadline = job.retry_not_before ?? job.attempts.at(-1)?.retry_not_before;
		if (deadline && !["succeeded", "cancelled", "stale"].includes(job.state)) {
			lines.push([{ t: `Provider retry-not-before · ${safe(job.id)}: ${safe(deadline)}`, s: "warning" }]);
		}
	}
	return lines;
}

export function projectTranslationProgress(manifest: Manifest, pipeline?: Pipeline, queue?: Queue): Line[] {
	return [...progress(manifest), [], ...(pipeline ? pipelineLines(pipeline, manifest) : queueLines(queue, manifest))];
}

export default function translationProgress(pi: ExtensionAPI) {
	pi.registerCommand("translation-progress", {
		description: "Живой прогресс перевода: /translation-progress [путь к RUN]",
		handler: async (args, ctx) => {
			if (!ctx.hasUI) return;
			let path = args.trim().replace(/^(?:"(.*)"|'(.*)')$/, "$1$2");
			if (!path) {
				const parent = resolve(ctx.cwd, "artifacts");
				const directories = await readdir(parent, { withFileTypes: true }).catch(error => {
					if (error.code === "ENOENT") return [];
					throw error;
				});
				const choices = (await Promise.all(directories.filter(d => d.isDirectory()).map(async d => {
					try {
						await access(join(parent, d.name, "manifest.json"));
						return join("artifacts", d.name);
					} catch { return undefined; }
				}))).filter((p): p is string => p !== undefined).sort().reverse();
				if (!choices.length) {
					ctx.ui.notify("RUN не найден. Укажите каталог: /translation-progress <RUN>", "warning");
					return;
				}
				path = (choices.length === 1 ? choices[0] : await ctx.ui.select("Выберите RUN", choices)) ?? "";
				if (!path) return;
			}
			const run = resolve(ctx.cwd, path);
			const readManifest = jsonFile<Manifest>(join(run, "manifest.json"));
			const readQueue = jsonFile<Queue>(join(run, "work-queue.json"), true);
			const readPipeline = jsonFile<Pipeline>(join(run, "pipeline/state.json"), true);
			await ctx.ui.custom<void>((_ui, _theme, keybindings, done) => {
				const lines = signal<Line[]>([]);
				const warning = signal("");
				let disposed = false;
				let updating = false;
				let previous: Manifest | undefined;
				let previousQueue: Queue | undefined;
				let previousPipeline: Pipeline | undefined;
				const refresh = async () => {
					if (disposed || updating) return;
					updating = true;
					try {
						const [manifest, pipeline] = await Promise.all([readManifest(), readPipeline()]);
						const queue = pipeline === undefined ? await readQueue() : undefined;
						if (disposed) return;
						if (!manifest) throw new Error("Нет манифеста RUN");
						if (manifest !== previous || queue !== previousQueue || pipeline !== previousPipeline) {
							lines.set(projectTranslationProgress(manifest, pipeline, queue));
							previous = manifest;
							previousQueue = queue;
							previousPipeline = pipeline;
						}
						warning.set("");
					} catch (error) {
						if (!disposed) warning.set(`Нет свежих данных: ${safe(error instanceof Error ? error.message : String(error))}`);
					} finally {
						updating = false;
					}
				};
				const timer = ctx.setInterval(refresh, INTERVAL_MS);
				onCleanup(() => {
					disposed = true;
					ctx.clearTimer(timer);
				});
				void refresh();
				return jsx("col", {
					onKey: (key: Parameters<typeof keybindings.matches>[0]) => {
						if (key.id === "escape" || keybindings.matches(key, "app.interrupt")) {
							done();
							return true;
						}
						return false;
					},
					children: [
						jsx("text", { spans: [{ t: `Перевод · ${safe(basename(run))}`, s: "accent strong" }] }),
						jsx("text", { spans: [{ t: "Обновляется каждые 2 с · Esc — закрыть", s: "dim" }] }),
						() => lines().map(spans => jsx("text", { spans })),
						() => warning() ? jsx("text", { spans: [{ t: warning(), s: "warning" }] }) : null,
					],
				});
			}, { overlay: true, fullscreen: true });
		},
	});
}
