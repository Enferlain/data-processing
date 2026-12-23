# Data Processing — Exploration and Possibilities

**Repository:** [Enferlain/data-processing](https://github.com/Enferlain/data-processing)  
**Created:** 2026-12-23  
**Status:** Exploration (research agenda, not an active implementation plan)  
**Companion:** [Capability exploration and long-term potential](capability-exploration.md)

## Purpose

Explore what the repository already enables, how its capabilities can be combined, and what interesting applications could emerge from its existing foundations.



The goal is not necessarily to implement new features, but to better understand and utilize what we have built.

## Areas to explore

### Local files and reverse discovery

- Identify arbitrary local files without accompanying metadata.
- Reverse lookup using exact hashes, perceptual hashes and other fingerprints.
- Reconstruct sources, authorship, publication history and alternative representations.
- Cross-reference existing local collections without moving or duplicating files.
- Discover higher-quality versions and missing originals.
- Investigate integration with existing NAS storage and media collections.

### Works and relationships

- Explore how works, posts, assets and representations relate.
- Distinguish identical copies, variants, edits, crops, translations and derivatives.
- Investigate relationship traversal and graph visualization.
- Explore multi-page works, series, collections and pools.
- Determine how relationships can improve other workflows.

### Historical data and preservation

- Reconstruct historical metadata and source states.
- Track account renames, aliases, deleted posts and replaced media.
- Explore source revisions and location histories.
- Detect changes between observations.
- Investigate preserving useful information about disappearing online content.

### Search and data exploration

- Explore existing search capabilities and filtering.
- Combine searches across providers, identities, tags, relationships and observations.
- Investigate faceted search and exploratory browsing.
- Explore questions that can be answered entirely from retained data.
- Consider semantic search and embeddings where they provide meaningful benefits.

### External reference datasets

- Review existing local reference indexes.
- Explore additional publicly available datasets and database exports.
- Determine which information can be obtained offline instead of through live requests.
- Investigate incremental updates and historical dataset comparisons.
- Explore cross-database enrichment beyond the currently implemented workflows.

### Artist and portfolio intelligence

- Explore artist dossiers and cross-platform portfolio reconstruction.
- Investigate coverage, missing works and exclusive publications.
- Compare attribution and metadata disagreements across providers.
- Analyze artist activity, publication patterns and platform overlap.
- Explore relationships between identities, accounts, aliases and attributed works.

### Similarity and matching research

- Review existing matching methods and research findings.
- Explore exact, perceptual, crop-resistant and embedding-based matching.
- Utilize retained evidence and reviewed pairs as evaluation corpora.
- Investigate difficult negative examples and ambiguous relationships.
- Evaluate existing external tools and models before developing new ones.

### Dataset generation

- Generate specialized datasets from retained media and metadata.
- Explore reproducible selection and filtering policies.
- Preserve per-field provenance and attribution.
- Deduplicate by bytes, work identity or version family.
- Investigate dataset quality, completeness and contamination.
- Explore potential Hugging Face dataset publications where appropriate.

### Personal collection management

- Explore likes, bookmarks and other collection membership as independent information layers.
- Reconstruct collections across platforms.
- Identify unavailable or missing content.
- Organize collections without changing underlying storage.
- Investigate integration with existing library management tools.

### Interfaces and accessibility

- Explore a general-purpose web interface for browsing the catalog.
- Interactive relationship graphs and timelines.
- Visual media and portfolio exploration.
- API and MCP access for agents.
- Queryable, selectively shareable projections.
- Integration with existing applications rather than unnecessarily replacing them.

### Beyond media

Investigate whether the provenance kernel could support other data families:

- Research papers and citations.
- Software repositories, releases and dependencies.
- Websites and historical snapshots.
- Documents and personal archives.
- Product information and historical changes.
- General entity resolution across heterogeneous databases.
- Structured knowledge and reference collections.

Avoid premature generalization. Identify concrete applications that naturally benefit from the existing architecture.

## Questions to keep in mind

- What can we already do that we haven't actually tried?
- What information have we collected but barely utilized?
- Which capabilities become more useful when combined?
- What can be derived without additional network requests?
- What existing tools could consume or complement our data?
- What interesting questions can the catalog answer?
- What could become useful outside the original media workflow?
- Which limitations are fundamental, and which are merely missing interfaces?

## Exploration approach

For each area, investigate:

1. Existing implementation and supported operations.
2. Actual behavior against the live catalog.
3. Available data and its completeness.
4. Interesting combinations with other capabilities.
5. Existing external tools and approaches.
6. Limitations and unexplored possibilities.

Distinguish between implemented, validated, underutilized and hypothetical capabilities.



Exploration does not automatically imply a new implementation task.

## References

- [Repository README](../../README.md)
- [Architecture map](../architecture.md)
- [Roadmap](../../ROADMAP.md)
- [Capability matrix](../audit/capability-matrix.md)
- [Live catalog baseline](../audit/live-baseline.md)
- [Provenance kernel plan](../plans/provenance-kernel.md)
- [Research investigations](OPEN-INVESTIGATIONS.md)
- [Capability exploration and long-term potential](capability-exploration.md)
