// The admin console, which has unfixed vulnerabilities (docs/adr/0015): it must never be
// reachable without signing in. A new app starts without authentication, so every deployment
// closes the app to the internet, sets authentication, and only then opens it. If a step
// fails, the app stays closed.
param name string
param location string
param environmentId string
param image string
param deploymentId string
param apiUrl string
param clientId string
param userObjectId string
@secure()
param adminApiKey string
@secure()
param authSecret string
param registryUsername string
@secure()
param registryPassword string

var secrets = {
  'admin-api-key': adminApiKey
  'auth-secret': authSecret
}
var env = [
  { name: 'PP_ADMIN_API_URL', value: apiUrl }
  { name: 'PP_ADMIN_API_KEY', secretRef: 'admin-api-key' }
  { name: 'CHAINLIT_AUTH_SECRET', secretRef: 'auth-secret' }
  { name: 'PP_DEPLOYMENT_ID', value: deploymentId }
  // Never set PP_ADMIN_LOCAL_OPERATOR here: it signs everyone in.
]

module closed 'container-app.bicep' = {
  name: 'admin-closed-${deploymentId}'
  params: {
    name: name
    location: location
    environmentId: environmentId
    image: image
    port: 8001
    external: false
    secrets: secrets
    env: env
    registryUsername: registryUsername
    registryPassword: registryPassword
  }
}

resource app 'Microsoft.App/containerApps@2025-01-01' existing = {
  name: name
}

resource auth 'Microsoft.App/containerApps/authConfigs@2025-01-01' = {
  parent: app
  name: 'current'
  dependsOn: [closed]
  properties: {
    platform: { enabled: true }
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    httpSettings: { requireHttps: true }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        // No client secret: only the ID token is needed, so there is nothing to rotate.
        registration: {
          clientId: clientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
        }
        validation: {
          allowedAudiences: [clientId]
          defaultAuthorizationPolicy: {
            allowedPrincipals: { identities: [userObjectId] }
          }
        }
      }
    }
  }
}

module open 'container-app.bicep' = {
  name: 'admin-open-${deploymentId}'
  dependsOn: [auth]
  params: {
    name: name
    location: location
    environmentId: environmentId
    image: image
    port: 8001
    external: true
    secrets: secrets
    env: env
    registryUsername: registryUsername
    registryPassword: registryPassword
  }
}
