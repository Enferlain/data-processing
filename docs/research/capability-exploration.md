# Data Processing — Capability Exploration and Long-Term Potential

**Created:** 2026-12-23  
**Status:** Exploration (research agenda, not an active implementation plan)  
**Companion:** [Exploration and possibilities](exploration-and-possibilities.md)

## Core vision

Build a system that continuously gathers, connects, verifies, enriches, and organizes information from heterogeneous sources into a persistent, queryable knowledge layer.

The system should not merely collect records. Every newly acquired piece of information should potentially improve what is known about existing records, identities, works, representations, and sources.

Media is the initial domain, but the underlying principles should apply to other data families.

## Knowledge propagation and cascading discovery

Investigate how knowledge can cascade through the catalog when new evidence becomes available.

For example, discovering that two accounts belong to the same artist should make their respective portfolios, aliases, source references, and associated metadata discoverable through that identity.

Similarly, establishing that several images represent the same underlying artwork should make it possible to connect their sources, metadata, versions, and available files.

Potential propagation paths:

- Identity → accounts → portfolios → works → representations.
- File → exact hash → matching records → sources → attribution.
- Artwork → alternative versions → reposts → original publication.
- Artist → aliases → external references → previously unknown accounts.
- Tag → aliases → implications → equivalent concepts on other platforms.
- Collection → members → related works → creators.
- Newly retrieved evidence → reconsideration of existing unresolved relationships.

Discovery should be iterative. Information obtained during one operation should be usable as the starting point for further discovery, enrichment, and verification.

However, propagation must respect the meaning of each relationship. Two files being byte-identical does not establish that their uploaders are the same person. Two images being variants does not necessarily mean every metadata field applies to both.

The objective is evidence-backed knowledge propagation, not uncontrolled inheritance or recursive crawling.

## Persistent item identity

An item should remain identifiable independently of where it is stored, how it was discovered, or which representation is currently being used.

Investigate the relationships between:

- Abstract works.
- Individual pages or components.
- Versions and revisions.
- Original and derived representations.
- Physical files and verified byte content.
- Remote posts and publications.
- Local and remote storage locations.
- Creators, uploaders, owners, and attribution entities.

An item may exist on multiple websites, in multiple local catalogs, in different resolutions, or in different formats while retaining its relationship to the same underlying work.

Downstream applications should be able to refer to persistent catalog identities rather than relying exclusively on filenames, paths, URLs, or provider-specific IDs.

## Rich, normalized, queryable metadata

Each item should develop an increasingly detailed metadata profile assembled from multiple sources.

Potential information includes:

| Category | Examples |
|---|---|
| Identity | Stable identifiers, aliases, creator identities |
| Content | Tags, subjects, characters, species, categories, descriptions |
| Technical | Dimensions, format, codec, hashes, compression, quality |
| Relationships | Original, variant, crop, edit, duplicate, collection membership |
| Attribution | Creator, uploader, collaborators, attributed source |
| Temporal | Creation, publication, modification, observation dates |
| Availability | Remote availability, local holdings, missing files |
| Provenance | Origin of each fact, evidence, confidence, review history |
| Engagement | Favorites, scores, bookmarks, popularity |
| Rights | Known licensing, permissions, usage restrictions |
| Derived information | Captions, embeddings, OCR, classifications, quality assessments |

Metadata should retain provider-specific information while also supporting normalized cross-provider queries.

Distinguish between directly observed facts, provider declarations, locally verified facts, inferred information, model-generated annotations, and reviewed conclusions.

Conflicting information should remain inspectable rather than being silently discarded.

## Unified querying and retrieval

The desired experience is to query what is wanted, rather than manually figuring out which provider, database, or folder contains it.

For example:

> Find all works by this artist, including confirmed aliases and accounts, across every known source. Group equivalent works, identify available originals, show metadata coverage, and retrieve missing files where possible.

Other potential queries:

- Find images belonging to a particular category across all known sources.
- Find works containing a specific combination of normalized tags.
- Find the highest-quality available representation of each work.
- Find artworks saved locally that have no known attribution.
- Find works by an artist that are missing from the local collection.
- Find historical versions of an image that has subsequently changed.
- Find items with contradictory metadata or uncertain identities.
- Find related works using visual, textual, semantic, or structural similarity.

Queries should potentially span several information layers:

- Existing catalog records.
- Registered external reference datasets.
- Local files and storage systems.
- Other independently maintained catalogs.
- Live provider lookups.
- Derived search indexes and embeddings.

Investigate how queries can produce acquisition or enrichment plans when the requested information is not already available.

Querying, discovery, enrichment, and downloading should remain distinguishable operations, even when composed into a single workflow.

## Model training and dataset construction

Model training is an important example of what this infrastructure could enable.

Instead of manually downloading images, sorting directories, removing duplicates, collecting tags, and constructing training metadata independently for each project, a dataset could be defined as a reproducible query over the catalog.

Investigate support for:

- Artist-specific, character-specific, category-specific, and concept-specific datasets.
- Combining metadata from multiple providers.
- Preserving both normalized and provider-native tags.
- Selecting original or highest-quality representations.
- Exact and perceptual deduplication.
- Grouping variants and related works.
- Excluding unwanted content or low-quality representations.
- Filtering by resolution, aspect ratio, format, or other technical characteristics.
- Identifying uncertain attribution and unreliable annotations.
- Generating captions and training annotations with different models.
- Comparing annotations and selecting them according to policy.
- Balancing datasets across concepts, artists, or categories.
- Preventing related works from leaking between training and evaluation splits.
- Tracking licensing, permissions, and source provenance.
- Fetching missing samples on demand.
- Generating reproducible, versioned dataset manifests.

Training datasets should be projections of the catalog, not disconnected collections that lose their relationship to the original data.

A derived caption, crop, converted image, latent, or embedding should remain traceable to its input, producing method, model version, and parameters.

Different datasets should be able to reuse the same underlying items without duplicating all their data.

## Other potential applications

### Personal media library

Organize large collections automatically, discover missing metadata, identify duplicates and better-quality copies, reconstruct sources, and explore collections by creator, subject, or relationship.

### Digital preservation

Retain historical observations of deleted posts, changed accounts, unavailable files, replaced artwork, and disappearing sources. Preserve evidence even when the original resource no longer exists.

### Research and analytics

Study cross-platform overlap, artist migration, publication patterns, tagging practices, metadata quality, content propagation, and historical changes.

### Recommendation and discovery

Discover related artists, works, collections, and concepts using explicit relationships, shared metadata, personal preferences, and similarity indexes.

### Automated collection management

Maintain desired collections based on declarative criteria, discover newly available works, identify missing holdings, and selectively acquire or update them.

### AI agent integration

Provide agents with structured access to retained knowledge, provenance, search, discovery, and acquisition capabilities through APIs or MCP.

Agents should be able to investigate an item using the catalog's existing information before initiating external requests.

### Benchmark construction

Generate evaluation corpora for image similarity, duplicate detection, attribution, entity resolution, retrieval, captioning, tagging, and metadata normalization.

Use reviewed relationships, verified facts, and difficult negative examples where available.

### Interoperability

Expose catalog knowledge to external applications such as media browsers, image organizers, training tools, NAS services, search engines, knowledge graphs, and visualization tools.

External applications should not need to reproduce the catalog's discovery and verification machinery.

### Non-media data families

Investigate how the same principles could apply to documents, research papers, software repositories, datasets, web archives, products, and other collections of heterogeneous information.

Avoid prematurely generalizing the implementation, but identify genuinely reusable capabilities.

## Areas to explore in the existing repository

- Provenance kernel and its actual generalization boundaries.
- Identity resolution and evidence dependence.
- Relationship graphs and safe transitive inference.
- Work identity, representation identity, and file identity.
- Existing discovery mechanisms and cascading discovery opportunities.
- Local file discovery and historical hash matching.
- External reference datasets and local search indexes.
- Cross-platform tag normalization and concept relationships.
- Source revisions, temporal queries, and location tracking.
- Artist dossiers, portfolios, and coverage reports.
- Similarity research and candidate generation.
- Metadata enrichment and derived annotations.
- Search, query composition, and acquisition planning.
- Export projections and reproducible dataset construction.
- Integration with external storage, catalogs, and applications.
- Interactive browsing and knowledge graph visualization.

For each area, investigate what already exists, what is operational but underutilized, what is missing, and what new applications become possible by combining existing capabilities.

## Open design questions

- How should new evidence trigger reconsideration or enrichment of related items?
- Which information can safely propagate across each relationship type?
- How should uncertainty, conflicting evidence, and dependent evidence be represented?
- How can discovery cascade without becoming an uncontrolled crawl?
- How should identities and downstream references survive merges, splits, and corrections?
- How can multiple independently maintained catalogs cooperate?
- How should normalized concepts coexist with provider-native terminology?
- How can missing information be discovered or acquired as part of fulfilling a query?
- Which derived information should be persisted, and which should be computed on demand?
- How can downstream applications reproduce earlier selections after catalog knowledge changes?
- What capabilities become possible when the catalog is treated as infrastructure rather than a standalone application?

## Guiding principle

**Collect once, connect continuously, verify explicitly, and reuse everywhere.**

Every useful observation should increase the potential value of the wider catalog. Every downstream application should be able to benefit from accumulated knowledge without having to reconstruct it independently.

The objective is not necessarily to build every application inside this repository. It is to build the foundation that makes those applications possible.

## References

- [Documentation index](../README.md)
- [Architecture map](../architecture.md)
- [Roadmap](../../ROADMAP.md)
- [Provenance kernel plan](../plans/provenance-kernel.md)
- [Foundational capability audit](../audit/README.md)
- [Exploration and possibilities](exploration-and-possibilities.md)
