select status
from {{ ref('paperless_current_routes') }}
where (status = 'revoked' and (paperless_version_id is not null or content_fingerprint is not null
                               or metadata_revision is not null or has_archive_version is not null))
   or (status <> 'revoked' and (content_fingerprint is null or content_fingerprint !~ '^[a-f0-9]{64}$'
                                or metadata_revision is null or metadata_revision !~ '^[a-f0-9]{64}$'
                                or has_archive_version is null))
   or (status = 'ready' and processing_profile <> 'paperless-text-v1' and paperless_version_id is null)
   or (status = 'ready' and processing_profile = 'paperless-archive-pages-ai-v1' and not has_archive_version)
