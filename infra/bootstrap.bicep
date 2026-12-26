// Run once by the subscription owner, before the first deployment (docs/ops/deploy.md).
// Creates the resource group, the identity GitHub Actions signs in as, and the budget alert.
targetScope = 'subscription'

param location string = 'japaneast'
param resourceGroupName string = 'rg-prompt-puzzle'

@description('Subject of the GitHub OIDC token. It contains immutable IDs; see docs/ops/deploy.md')
param githubSubject string

@description('Receives the budget alerts')
param alertEmail string

@description('In the billing currency of the subscription, for example 100 (JPY)')
param budgetAmount int = 100

@description('First day of the current month, yyyy-MM-01')
param budgetStart string = utcNow('yyyy-MM-01')

resource group 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
}

module identity 'modules/deploy-identity.bicep' = {
  name: 'deploy-identity'
  scope: group
  params: {
    location: location
    githubSubject: githubSubject
  }
}

// Notifies only; it does not stop charges.
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'prompt-puzzle'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStart }
    notifications: {
      firstCharge: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 10
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
      reached: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 100
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
    }
  }
}

output deployClientId string = identity.outputs.clientId
output tenantId string = tenant().tenantId
output subscriptionId string = subscription().subscriptionId
output resourceGroup string = group.name
