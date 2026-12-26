// GitHub Actions signs in as this identity with OIDC: there is no password to store.
param location string
param githubSubject string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'prompt-puzzle-deploy'
  location: location

  resource github 'federatedIdentityCredentials' = {
    name: 'github-main'
    properties: {
      issuer: 'https://token.actions.githubusercontent.com'
      subject: githubSubject
      audiences: ['api://AzureADTokenExchange']
    }
  }
}

// Contributor on this resource group only: it cannot grant roles or touch anything else.
var contributor = 'b24988ac-6180-42a0-ab88-20f7382dd24c'

resource access 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resourceGroup().id, identity.id, contributor)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', contributor)
  }
}

output clientId string = identity.properties.clientId
