// Values come from environment variables: GitHub Actions sets them from repository secrets.
using 'main.bicep'

param imageRepository = readEnvironmentVariable('IMAGE_REPOSITORY')
param imageTag = readEnvironmentVariable('IMAGE_TAG')
param deploymentId = readEnvironmentVariable('DEPLOYMENT_ID')
param registryUsername = readEnvironmentVariable('GHCR_PULL_USERNAME', '')
param registryPassword = readEnvironmentVariable('GHCR_PULL_TOKEN', '')
param databaseUrl = readEnvironmentVariable('PP_DATABASE_URL')
param sessionSecret = readEnvironmentVariable('PP_SESSION_SECRET')
param geminiApiKey = readEnvironmentVariable('PP_GEMINI_API_KEY', '')
param adminClientId = readEnvironmentVariable('ADMIN_ENTRA_CLIENT_ID', '')
param adminUserObjectId = readEnvironmentVariable('ADMIN_USER_OBJECT_ID', '')
param adminApiKey = readEnvironmentVariable('PP_ADMIN_API_KEY', '')
param adminAuthSecret = readEnvironmentVariable('CHAINLIT_AUTH_SECRET', '')
