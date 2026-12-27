// Everything that runs in Azure, deployed into one existing resource group.
// The group, the deployment identity and the budget come from bootstrap.bicep.
// Resource list and costs: infra/README.md. Do not add resources that can be billed.
targetScope = 'resourceGroup'

param location string = resourceGroup().location

@description('Where the apps run: the region of the Neon database, Singapore (docs/adr/0020)')
param appLocation string = 'southeastasia'

@description('Image names without tags, for example ghcr.io/<owner>/<repo>')
param imageRepository string

@description('The tag of all three images: the commit they were built from')
param imageTag string

@description('Changes on every deployment, so that new secret values reach the containers')
param deploymentId string

@description('Only needed while the images are private. Leave both empty for public images')
param registryUsername string = ''
@secure()
param registryPassword string = ''

@secure()
param databaseUrl string
@secure()
param sessionSecret string
@description('Empty: the game runs in demo mode')
@secure()
param geminiApiKey string = ''

@description('Client ID of the Entra ID app registration for the admin console. Empty: no console')
param adminClientId string = ''
@description('Object ID of the only user who may sign in to the admin console')
param adminUserObjectId string = ''
@secure()
param adminApiKey string = ''
@secure()
param adminAuthSecret string = ''

var prefix = 'prompt-puzzle'
var deployAdmin = !empty(adminClientId) && !empty(adminUserObjectId)
var demoOnly = empty(geminiApiKey)

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    // Included in the ingestion price; longer retention is billed.
    retentionInDays: 30
    // About 3 GB a month at most; 5 GB a month are free.
    workspaceCapping: { dailyQuotaGb: json('0.1') }
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${prefix}-insights'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
    // Keep client addresses masked.
    DisableIpMasking: false
  }
}

// No virtual network of our own: that would add a billed load balancer and public IPs.
resource environment 'Microsoft.App/managedEnvironments@2025-01-01' = {
  // Named after its region: moving means a new environment, and deleting one can take very long.
  name: '${prefix}-env-sea'
  location: appLocation
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
    // Consumption only: a dedicated profile has a management fee.
    workloadProfiles: [
      { name: 'Consumption', workloadProfileType: 'Consumption' }
    ]
  }
}

module api 'modules/container-app.bicep' = {
  name: 'api-${deploymentId}'
  params: {
    name: '${prefix}-api'
    location: appLocation
    environmentId: environment.id
    image: '${imageRepository}/prompt-puzzle-api:${imageTag}'
    port: 8000
    // With less, throttling alone breaks the gateway's 100 ms target (docs/adr/0020).
    size: 2
    // Never public: only apps in this environment can reach it (docs/adr/0010).
    external: false
    // Startup and liveness must not depend on the database; readiness does.
    livenessPath: '/healthz'
    readinessPath: '/readyz'
    registryUsername: registryUsername
    registryPassword: registryPassword
    secrets: union(
      {
        'database-url': databaseUrl
        'session-secret': sessionSecret
        'insights-connection': insights.properties.ConnectionString
      },
      demoOnly ? {} : { 'gemini-api-key': geminiApiKey }
    )
    env: concat(
      [
        { name: 'PP_ENVIRONMENT', value: 'azure' }
        { name: 'PP_DEPLOYMENT_ID', value: deploymentId }
        { name: 'PP_DATABASE_URL', secretRef: 'database-url' }
        // Neon needs a moment to wake up from zero.
        { name: 'PP_DATABASE_TIMEOUT_SECONDS', value: '10' }
        { name: 'PP_SESSION_SECRET', secretRef: 'session-secret' }
        { name: 'PP_APPLICATIONINSIGHTS_CONNECTION_STRING', secretRef: 'insights-connection' }
        { name: 'APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL', value: 'true' }
        { name: 'APPLICATIONINSIGHTS_CONTROLPLANE_DISABLED', value: 'true' }
      ],
      demoOnly
        ? [
            { name: 'PP_GAME_MODEL', value: 'mock' }
            { name: 'PP_JUDGE_MODEL', value: 'mock' }
          ]
        : [{ name: 'PP_GEMINI_API_KEY', secretRef: 'gemini-api-key' }]
    )
  }
}

module web 'modules/container-app.bicep' = {
  name: 'web-${deploymentId}'
  params: {
    name: '${prefix}-web'
    location: appLocation
    environmentId: environment.id
    image: '${imageRepository}/prompt-puzzle-web:${imageTag}'
    port: 3000
    external: true
    registryUsername: registryUsername
    registryPassword: registryPassword
    env: [
      { name: 'PP_API_URL', value: 'https://${api.outputs.fqdn}' }
      { name: 'PP_DEPLOYMENT_ID', value: deploymentId }
    ]
  }
}

module admin 'modules/admin.bicep' = if (deployAdmin) {
  name: 'admin-${deploymentId}'
  params: {
    name: '${prefix}-admin'
    location: appLocation
    environmentId: environment.id
    image: '${imageRepository}/prompt-puzzle-admin:${imageTag}'
    deploymentId: deploymentId
    apiUrl: 'https://${api.outputs.fqdn}'
    clientId: adminClientId
    userObjectId: adminUserObjectId
    adminApiKey: adminApiKey
    authSecret: adminAuthSecret
    registryUsername: registryUsername
    registryPassword: registryPassword
  }
}

output webUrl string = 'https://${web.outputs.fqdn}'
// Known before the console exists: the app registration needs it as its redirect URI.
output adminUrl string = 'https://${prefix}-admin.${environment.properties.defaultDomain}'
output adminDeployed bool = deployAdmin
